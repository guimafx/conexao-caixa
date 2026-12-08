"""Aplicativo unico para extracao incremental de PDFs Caixa SIGCB."""
import os
import queue
import re
import threading
import tkinter as tk
import webbrowser
import xml.etree.ElementTree as ET
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, urlparse

from pdf_caixa_local_core_v2 import baixar_pdf, claim_url, definir_servidor, servidor_permitido, upload_pdf, request_json, url_permitida


def explicar_erro(erro):
    """Traduz o erro do servidor para uma frase que o usuário entende."""
    texto = str(erro)
    if "nao confirma o sacado e os codigos" in texto or "pdf_nao_corresponde_cobranca" in texto:
        return ("o servidor recusou o PDF: a linha digitável não bate com a registrada "
                "(boleto vencido costuma vir da Caixa com nova data e valor). PDF ficou salvo na pasta local.")
    if "Claim invalido" in texto:
        return "a reserva deste boleto expirou; clique em Processar de novo."
    return texto


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("GestorConta - Extracao de PDFs Caixa")
        self.root.geometry("1050x680")
        self.admin_url = tk.StringVar()
        self.destino = tk.StringVar()
        self.logs_dir = tk.StringVar()
        self.status = tk.StringVar(value="Parado")
        self.resumo = tk.StringVar(value="Nenhum lote carregado")
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.jobs = []
        self.items = {}
        self.rows = {}
        self.server = None
        self.token = None
        self._build()
        self.root.after(100, self._drain)

    def _build(self):
        box = ttk.LabelFrame(self.root, text="Extracao incremental")
        box.pack(fill="x", padx=12, pady=10)
        ttk.Label(box, text="URL de administracao do lote").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(box, textvariable=self.admin_url).grid(row=0, column=1, columnspan=2, sticky="ew", padx=6, pady=6)
        ttk.Label(box, text="Pasta local de destino").grid(row=1, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(box, textvariable=self.destino).grid(row=1, column=1, sticky="ew", padx=6, pady=6)
        ttk.Button(box, text="Selecionar...", command=self.escolher_pasta).grid(row=1, column=2, padx=6, pady=6)
        ttk.Label(box, text="Pasta dos logs XML (opcional)").grid(row=2, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(box, textvariable=self.logs_dir).grid(row=2, column=1, sticky="ew", padx=6, pady=6)
        ttk.Button(box, text="Selecionar...", command=self.escolher_logs).grid(row=2, column=2, padx=6, pady=6)
        ttk.Label(box, text="URL Caixa manual (opcional)").grid(row=3, column=0, sticky="w", padx=6, pady=6)
        self.url_manual = tk.StringVar()
        ttk.Entry(box, textvariable=self.url_manual).grid(row=3, column=1, sticky="ew", padx=6, pady=6)
        ttk.Button(box, text="Aplicar à selecionada", command=self.aplicar_url).grid(row=3, column=2, padx=6, pady=6)
        actions = ttk.Frame(box); actions.grid(row=4, column=0, columnspan=3, sticky="w", padx=6, pady=6)
        self.carregar = ttk.Button(actions, text="Carregar pendentes", command=self.carregar_lote); self.carregar.pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Importar URLs dos logs", command=self.importar_urls_logs).pack(side="left", padx=(0, 6))
        self.processar = ttk.Button(actions, text="Processar", command=self.processar_lote); self.processar.pack(side="left", padx=(0, 6))
        self.parar = ttk.Button(actions, text="Parar", command=self.parar_lote, state="disabled"); self.parar.pack(side="left")
        ttk.Button(actions, text="Copiar URL", command=self.copiar_url).pack(side="left", padx=(18, 6))
        ttk.Button(actions, text="Abrir URL", command=self.abrir_url).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Copiar log", command=self.copiar_log).pack(side="left")
        box.columnconfigure(1, weight=1)
        ttk.Label(self.root, textvariable=self.resumo, font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=12)
        ttk.Label(self.root, textvariable=self.status).pack(anchor="w", padx=12, pady=(2, 8))
        frame = ttk.LabelFrame(self.root, text="Boletos")
        frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        cols = ("id", "nosso", "status", "url", "arquivo", "mensagem")
        self.tree = ttk.Treeview(frame, columns=cols, show="headings")
        for col, title, width in (("id", "ID", 80), ("nosso", "Nosso numero", 140), ("status", "Status", 130), ("url", "URL Caixa", 520), ("arquivo", "Arquivo local", 390), ("mensagem", "Mensagem", 300)):
            self.tree.heading(col, text=title); self.tree.column(col, width=width, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._linha_selecionada)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview); scroll.pack(side="right", fill="y"); self.tree.configure(yscrollcommand=scroll.set)
        logbox = ttk.LabelFrame(self.root, text="Log"); logbox.pack(fill="x", padx=12, pady=(0, 12))
        self.log = tk.Text(logbox, height=6, state="disabled", wrap="word"); self.log.pack(fill="x", padx=6, pady=6)

    def escolher_pasta(self):
        pasta = filedialog.askdirectory(title="Pasta de destino dos PDFs")
        if pasta: self.destino.set(pasta)

    def escolher_logs(self):
        pasta = filedialog.askdirectory(title="Pasta com os logs XML da Caixa")
        if pasta:
            self.logs_dir.set(pasta)

    @staticmethod
    def _texto_xml(elemento):
        return (elemento.text or "").strip()

    def _url_do_xml(self, caminho):
        try:
            raiz = ET.parse(caminho).getroot()
        except (OSError, ET.ParseError):
            return ""
        for elemento in raiz.iter():
            nome = elemento.tag.rsplit("}", 1)[-1].upper()
            if nome in ("URL", "URL_BOLETO"):
                url = self._texto_xml(elemento)
                if url_permitida(url):
                    return url
        return ""

    def importar_urls_logs(self):
        pasta = self.logs_dir.get().strip()
        if not pasta or not os.path.isdir(pasta):
            messagebox.showwarning("Logs XML", "Selecione a pasta que contém os arquivos *-caixa-response.xml.")
            return
        if not self.items:
            messagebox.showwarning("Logs XML", "Carregue o lote antes de importar os logs.")
            return

        por_id = {}
        por_nosso = {}
        encontrados = 0
        invalidos = 0
        padrao = re.compile(r"cobranca-(\d+)-nosso-([0-9]+)-caixa-response\.xml$", re.IGNORECASE)
        for raiz, _diretorios, arquivos in os.walk(pasta):
            for nome in arquivos:
                if not nome.lower().endswith("-caixa-response.xml"):
                    continue
                caminho = os.path.join(raiz, nome)
                correspondencia = padrao.search(nome)
                if not correspondencia:
                    continue
                url = self._url_do_xml(caminho)
                if not url:
                    invalidos += 1
                    continue
                por_id[correspondencia.group(1)] = url
                por_nosso[correspondencia.group(2).lstrip("0") or "0"] = url
                encontrados += 1

        aplicados = 0
        for ident, item in self.items.items():
            nosso = str(item.get("nosso_numero", "")).strip().lstrip("0") or "0"
            url = por_id.get(ident) or por_nosso.get(nosso)
            if not url:
                continue
            item["download_url"] = url
            for job in self.jobs:
                if str(job.get("id_cobranca", "")) == ident:
                    job["download_url"] = url
            self._row(dict(item, mensagem="URL recuperada do XML local."))
            aplicados += 1

        self._log("Logs XML: %s URL(s) encontrada(s), %s aplicada(s), %s sem URL válida." % (encontrados, aplicados, invalidos))

    def _parse_admin(self):
        raw = self.admin_url.get().strip()
        parsed = urlparse(raw)
        if parsed.scheme.lower() != "https" or not parsed.netloc:
            raise ValueError("Informe a URL HTTPS de administracao.")
        server = "%s://%s" % (parsed.scheme.lower(), parsed.netloc)
        definir_servidor(server)
        if not servidor_permitido(server):
            raise ValueError("Servidor invalido na URL do ticket.")
        parts = [p for p in parsed.path.split("/") if p]
        if "adminextracaopdf" not in parts or "ticket" not in parts:
            raise ValueError("Use a URL /lotedownboletos/adminextracaopdf/.../ticket/...")
        ticket = parts[parts.index("ticket") + 1] if parts.index("ticket") + 1 < len(parts) else ""
        if len(ticket) != 64 or any(c not in "0123456789abcdefABCDEF" for c in ticket):
            raise ValueError("Ticket invalido ou incompleto.")
        return server, ticket

    def _set_running(self, running):
        self.carregar.configure(state="disabled" if running else "normal")
        self.processar.configure(state="disabled" if running else "normal")
        self.parar.configure(state="normal" if running else "disabled")
        self.status.set("Processando" if running else "Parado")

    def carregar_lote(self):
        try: self.server, self.token = self._parse_admin()
        except ValueError as e: messagebox.showwarning("URL invalida", str(e)); return
        host = urlparse(self.server).hostname
        if not messagebox.askyesno(
            "Confirmar servidor",
            "Os PDFs serao enviados para:\n\n%s\n\nEste e o endereco do sistema da sua empresa?" % host,
        ):
            self.server, self.token = None, None
            return
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        status, payload = request_json(self.server + "/pdflocal/listar", self.token)
        if status != 200 or payload.get("status") != "ok":
            self.events.put(("log", "Falha ao carregar: HTTP %s %s" % (status, payload))); return
        todos = payload.get("cobrancas", [])
        self.items = {str(item.get("id_cobranca", "")): dict(item) for item in todos}
        self.jobs = [x for x in todos if x.get("status") not in ("concluido", "s3_pendente")]
        self.events.put(("loaded", (len(todos), len(self.jobs))))
        for item in todos: self.events.put(("row", item))

    def processar_lote(self):
        if not self.jobs: messagebox.showwarning("Sem pendencias", "Carregue o lote antes de processar."); return
        destino = self.destino.get().strip()
        if not destino: messagebox.showwarning("Pasta ausente", "Selecione a pasta local de destino."); return
        try: os.makedirs(destino, exist_ok=True)
        except OSError as e: messagebox.showerror("Pasta invalida", str(e)); return
        self.stop_event.clear(); self._set_running(True)
        threading.Thread(target=self._process, args=(destino, list(self.jobs)), daemon=True).start()

    def parar_lote(self): self.stop_event.set(); self.events.put(("log", "Parada solicitada; concluindo o item atual."))

    def _selected_id(self):
        selecionados = self.tree.selection()
        if not selecionados:
            raise ValueError("Selecione uma cobrança na lista.")
        valores = self.tree.item(selecionados[0], "values")
        return str(valores[0])

    def _linha_selecionada(self, _event=None):
        try:
            ident = self._selected_id()
        except ValueError:
            return
        self.url_manual.set((self.items.get(ident, {}).get("download_url") or "").strip())

    def aplicar_url(self):
        try:
            ident = self._selected_id()
            url = self.url_manual.get().strip()
            if not url_permitida(url):
                raise ValueError("Informe uma URL HTTPS direta e válida da Caixa SIGCB.")
            item = self.items.get(ident)
            if not item:
                raise ValueError("Cobrança não encontrada na lista.")
            item["download_url"] = url
            for job in self.jobs:
                if str(job.get("id_cobranca", "")) == ident:
                    job["download_url"] = url
            self._row(dict(item, mensagem="URL Caixa informada manualmente; pronta para processar."))
            self._log("URL Caixa aplicada à cobrança %s." % ident)
        except ValueError as error:
            messagebox.showwarning("URL Caixa", str(error))

    def _selected_url(self):
        ident = self._selected_id()
        item = self.items.get(ident, {})
        url = (item.get("download_url") or "").strip()
        if not url:
            valores = self.tree.item(self.tree.selection()[0], "values")
            url = str(valores[3]).strip() if len(valores) > 3 else ""
        if not url_permitida(url):
            raise ValueError("A cobrança selecionada ainda não possui URL oficial Caixa.")
        return url

    def copiar_url(self):
        try:
            url = self._selected_url()
            self.root.clipboard_clear(); self.root.clipboard_append(url); self.root.update()
            self._log("URL Caixa copiada para a área de transferência.")
        except ValueError as error:
            messagebox.showwarning("URL Caixa", str(error))

    def abrir_url(self):
        try:
            webbrowser.open(self._selected_url(), new=2)
        except ValueError as error:
            messagebox.showwarning("URL Caixa", str(error))

    def copiar_log(self):
        texto = self.log.get("1.0", "end-1c")
        self.root.clipboard_clear(); self.root.clipboard_append(texto); self.root.update()
        self._log("Log copiado para a área de transferência.")

    def _process(self, destino, jobs):
        ok = erro = 0
        for item in jobs:
            if self.stop_event.is_set(): break
            ident = int(item.get("id_cobranca", 0)); url = item.get("download_url", ""); caminho = ""
            if not url_permitida(url):
                self.events.put(("row", {
                    "id_cobranca": ident,
                    "status": "aguardando_url",
                    "mensagem": "URL não encontrada nos logs; cobrança não foi enviada.",
                }))
                self.events.put(("log", "Cobrança %s mantida pendente: URL Caixa ausente." % ident))
                continue
            try:
                status, job = claim_url(self.server, ident, url, self.token)
                if status != 200 or job.get("status") not in ("job", "concluido"): raise RuntimeError("claim HTTP %s: %s" % (status, job))
                if job.get("status") == "concluido":
                    ok += 1; self.events.put(("row", {"id_cobranca": ident, "download_url": url, "status": "concluido", "mensagem": "Ja confirmado no servidor"})); continue
                pdf = baixar_pdf(job["download_url"])
                nome = "boleto-%s-%s.pdf" % (job.get("nosso_numero") or ident, ident)
                caminho = os.path.join(destino, nome)
                with open(caminho, "wb") as f: f.write(pdf)
                status, response = upload_pdf(self.server, self.token, job["claim"], ident, pdf)
                if status not in (200, 201) or response.get("status") not in ("concluido", "s3_pendente"): raise RuntimeError("upload HTTP %s: %s" % (status, response))
                ok += 1; self.events.put(("row", {"id_cobranca": ident, "download_url": job.get("download_url", url), "status": response.get("status"), "arquivo": caminho, "mensagem": "PDF salvo e enviado"}))
            except PermissionError as e:
                erro += 1; self.events.put(("row", {"id_cobranca": ident, "status": "pausada", "mensagem": str(e)}))
                self.events.put(("log", "Cobrança %s: %s" % (ident, e))); break
            except Exception as e:
                erro += 1; self.events.put(("row", {"id_cobranca": ident, "status": "erro", "arquivo": caminho, "mensagem": explicar_erro(e)}))
                self.events.put(("log", "Cobrança %s: %s" % (ident, explicar_erro(e))))
        self.events.put(("done", (ok, erro)))

    def _drain(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "log": self._log(data)
                elif kind == "loaded": self.resumo.set("Registrados: %s | Pendentes: %s" % data); self._log("Lote carregado.")
                elif kind == "row": self._row(data)
                elif kind == "done": self._set_running(False); self._log("Processamento encerrado: %s sucesso(s), %s erro(s)." % data); messagebox.showinfo("Processamento", "Sucessos: %s\nErros: %s" % data)
        except queue.Empty: pass
        self.root.after(100, self._drain)

    def _row(self, item):
        ident = str(item.get("id_cobranca", ""))
        atual = self.items.get(ident, {})
        atual.update(item)
        self.items[ident] = atual
        values = (ident, atual.get("nosso_numero", ""), atual.get("status", "pendente"), atual.get("download_url", ""), atual.get("arquivo", ""), atual.get("mensagem", ""))
        if ident in self.rows: self.tree.item(self.rows[ident], values=values)
        else: self.rows[ident] = self.tree.insert("", "end", values=values)

    def _log(self, text):
        self.log.configure(state="normal"); self.log.insert("end", text + "\n"); self.log.see("end"); self.log.configure(state="disabled")


if __name__ == "__main__":
    try:
        root = tk.Tk(); App(root); root.mainloop()
    except Exception:
        # Com pythonw nao ha console: grava o erro ao lado do app e avisa na tela.
        import traceback
        detalhe = traceback.format_exc()
        caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), "conexao-caixa-erro.log")
        try:
            with open(caminho, "w", encoding="utf-8") as arquivo:
                arquivo.write(detalhe)
        except OSError:
            pass
        try:
            messagebox.showerror("Conexao Caixa", "O aplicativo nao conseguiu abrir.\n\nDetalhes em:\n%s" % caminho)
        except Exception:
            pass
        raise
