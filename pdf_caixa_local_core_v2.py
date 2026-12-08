"""Nucleo HTTPS do aplicativo de lista de PDFs Caixa SIGCB."""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

MAX_PDF_BYTES = 5 * 1024 * 1024
CAIXA_HOST = "boletoonline.caixa.gov.br"
# O endereco do GestorConta nao fica no codigo: ele vem da URL do ticket
# colada pelo usuario e e fixado aqui por definir_servidor().
_SERVIDOR_HOST = None
_HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def host_valido(host):
    """Nome de dominio publico (nao aceita IP, localhost nem host sem ponto)."""
    return bool(_HOST_RE.match((host or "").lower()))


def definir_servidor(server):
    """Fixa a origem HTTPS do GestorConta tirada da URL do ticket."""
    global _SERVIDOR_HOST
    parsed = urllib.parse.urlparse((server or "").strip())
    if not servidor_formato_valido(parsed):
        raise ValueError("Servidor invalido na URL do ticket.")
    _SERVIDOR_HOST = parsed.hostname.lower()


def host_gestor_permitido(host):
    return _SERVIDOR_HOST is not None and (host or "").lower() == _SERVIDOR_HOST


def porta_https_permitida(parsed):
    try:
        return parsed.port in (None, 443)
    except ValueError:
        return False


def url_permitida(url):
    parsed = urllib.parse.urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""

    if parsed.scheme.lower() != "https" or parsed.username or parsed.password or not porta_https_permitida(parsed):
        return False
    return (
        host == CAIXA_HOST
        and bool(re.match(r"^/ecobranca/SIGCB/imprimir/[0-9]+/[0-9]+$", path))
        and not parsed.query
        and not parsed.fragment
    )


def servidor_formato_valido(parsed):
    return (
        parsed.scheme.lower() == "https"
        and host_valido(parsed.hostname)
        and not parsed.username
        and not parsed.password
        and porta_https_permitida(parsed)
        and parsed.path in ("", "/")
        and not parsed.query
        and not parsed.fragment
    )


def servidor_permitido(url):
    """Aceita somente a origem HTTPS que veio da URL do ticket."""
    parsed = urllib.parse.urlparse((url or "").strip())
    return servidor_formato_valido(parsed) and host_gestor_permitido(parsed.hostname)


class ServerRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if (
            parsed.scheme.lower() != "https"
            or not host_gestor_permitido(parsed.hostname)
            or parsed.username
            or parsed.password
            or not porta_https_permitida(parsed)
        ):
            raise RuntimeError("redirecionamento do servidor fora da origem autorizada")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class RedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not url_permitida(newurl):
            raise RuntimeError("redirecionamento fora da Caixa autorizada")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request_json(url, token, method="GET", body=None, headers=None):
    parsed = urllib.parse.urlparse((url or "").strip())
    if (
        parsed.scheme.lower() != "https"
        or not host_gestor_permitido(parsed.hostname)
        or parsed.username
        or parsed.password
        or not porta_https_permitida(parsed)
    ):
        raise RuntimeError("servidor HTTPS fora da origem autorizada")
    request_headers = {
        "Accept": "application/json",
        "Cache-Control": "no-cache",
        "X-Gestor-Pdf-Token": token,
        "User-Agent": "GestorConta-LocalPdfAgent/2.0",
    }
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, data=body, headers=request_headers, method=method)
    try:
        with urllib.request.build_opener(ServerRedirectHandler()).open(request, timeout=45) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        try:
            return error.code, json.loads(raw)
        except json.JSONDecodeError:
            return error.code, {"status": "http_error", "erro": raw[:300]}


def baixar_pdf(url):
    if not url_permitida(url):
        raise RuntimeError("URL rejeitada: use somente Caixa direta.")
    request = urllib.request.Request(
        url,
        headers={
            # A Caixa pode responder 406 quando recebe apenas
            # Accept: application/pdf. Negociamos como um navegador, mas
            # continuamos validando estritamente que o corpo seja PDF.
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
            "Referer": "https://boletoonline.caixa.gov.br/",
        },
        method="GET",
    )
    try:
        with urllib.request.build_opener(RedirectHandler()).open(request, timeout=45) as response:
            data = response.read(MAX_PDF_BYTES + 1)
            if response.status < 200 or response.status >= 300 or len(data) > MAX_PDF_BYTES or not data.startswith(b"%PDF-"):
                raise RuntimeError("resposta nao e um PDF valido")
            return data
    except urllib.error.HTTPError as error:
        if error.code in (403, 429):
            raise PermissionError("HTTP %s; fila pausada" % error.code)
        raise RuntimeError("HTTP %s ao obter PDF" % error.code)


def multipart(fields, filename, content):
    boundary = "----GestorContaPdf%s" % uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, name, value)).encode())
    chunks.append(("--%s\r\nContent-Disposition: form-data; name=\"pdf\"; filename=\"%s\"\r\nContent-Type: application/pdf\r\n\r\n" % (boundary, filename)).encode())
    chunks.append(content)
    chunks.append(("\r\n--%s--\r\n" % boundary).encode())
    return b"".join(chunks), "multipart/form-data; boundary=%s" % boundary


def claim_url(server, id_cobranca, download_url, token):
    body = urllib.parse.urlencode({"id_cobranca": str(id_cobranca), "download_url": download_url}).encode()
    status, response = request_json(
        server.rstrip("/") + "/pdflocal/claim",
        token,
        method="POST",
        body=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    if status in (403, 429):
        raise PermissionError("servidor respondeu HTTP %s; fila pausada" % status)
    return status, response


def upload_pdf(server, token, claim, id_cobranca, content):
    body, content_type = multipart({"id_cobranca": str(id_cobranca)}, "boleto-%s.pdf" % id_cobranca, content)
    status, response = request_json(
        server.rstrip("/") + "/pdflocal/receber",
        token,
        method="POST",
        body=body,
        headers={"Content-Type": content_type, "X-Gestor-Pdf-Claim": claim},
    )
    if status in (403, 429):
        raise PermissionError("servidor respondeu HTTP %s; fila pausada" % status)
    return status, response
