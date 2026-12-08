"""Conexão Caixa: baixa os PDFs dos boletos Caixa SIGCB pela internet local.

Aba "Em lote": usa o ticket do sistema e devolve cada PDF ao servidor.
Aba "Manual": baixa e abre o PDF de um link de boleto, sem ticket e sem servidor.
"""
import glob
import os
import queue
import re
import threading
import time
import tkinter as tk
import webbrowser
import xml.etree.ElementTree as ET
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, urlparse

# Versão do aplicativo: aumente a cada mudança publicada.
APP_VERSAO = "1.6.0"
APP_DATA = "08/12/2026"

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


# Status técnico do servidor -> (texto para o cliente, cor da linha, orientação).
STATUS_CLIENTE = {
    "concluido": ("✔ Já está no sistema", "ok", "PDF entregue ao GestorConta. Nada precisa ser feito."),
    "s3_pendente": ("✔ Entregue (finalizando)", "ok", "PDF recebido pelo GestorConta. Nada precisa ser feito."),
    "pendente": ("Aguardando download", "espera", "Clique em Processar para baixar e enviar."),
    "job": ("Baixando...", "espera", "Em andamento."),
    "em_download_local": ("Baixando...", "espera", "Em andamento em algum computador."),
    "aguardando_url": ("⚠ Sem link da Caixa", "atencao", "Falta o link da Caixa; veja a aba Logs XML."),
    "pausada": ("⚠ Pausado pela Caixa", "atencao", "A Caixa limitou os acessos; tente mais tarde."),
    "falha_recebimento": ("✖ Não aceito - tentar de novo", "erro", "O sistema recusou o PDF; clique em Processar novamente."),
    "erro": ("✖ Erro - tentar de novo", "erro", "Veja a mensagem e clique em Processar novamente."),
}


def status_cliente(codigo):
    codigo = (codigo or "pendente").strip()
    return STATUS_CLIENTE.get(codigo, (codigo, "espera", ""))


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("Conexão Caixa v%s - Extração de PDFs" % APP_VERSAO)
        self.root.geometry("1050x680")
        self.admin_url = tk.StringVar()
        self.destino = tk.StringVar()
        self.logs_dir = tk.StringVar()
        self.url_manual = tk.StringVar()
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
        # URL do ticket (entrada no sistema) fica acima das abas.
        topo = ttk.LabelFrame(self.root, text="Entrada no sistema")
        topo.pack(fill="x", padx=12, pady=(10, 4))
        ttk.Label(topo, text="URL do ticket").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(topo, textvariable=self.admin_url).grid(row=0, column=1, sticky="ew", padx=6, pady=6)
        topo.columnconfigure(1, weight=1)

        abas = ttk.Notebook(self.root)
        abas.pack(fill="both", expand=True, padx=12, pady=(4, 0))
        aba_lote = ttk.Frame(abas)
        aba_manual = ttk.Frame(abas)
        abas.add(aba_lote, text="  Em lote  ")
        aba_logs = ttk.Frame(abas)
        abas.add(aba_manual, text="  Manual  ")
        abas.add(aba_logs, text="  Logs XML  ")
        self._build_lote(aba_lote)
        self._build_manual(aba_manual)
        self._build_logs(aba_logs)

        logbox = ttk.LabelFrame(self.root, text="Log"); logbox.pack(fill="x", padx=12, pady=(6, 0))
        self.log = tk.Text(logbox, height=6, state="disabled", wrap="word"); self.log.pack(fill="x", padx=6, pady=6)
        rodape = ttk.Frame(self.root); rodape.pack(fill="x", padx=12, pady=(2, 8))
        ttk.Button(rodape, text="Copiar log", command=self.copiar_log).pack(side="left")
        ttk.Label(rodape, text="Conexão Caixa — versão %s (%s)" % (APP_VERSAO, APP_DATA), foreground="#667085").pack(side="right")

    def _build_lote(self, aba):
        """Aba "Em lote": baixa os boletos do ticket e devolve cada PDF ao servidor."""
        box = ttk.Frame(aba); box.pack(fill="x", padx=8, pady=(10, 4))
        ttk.Label(box, text="Pasta de destino").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(box, textvariable=self.destino).grid(row=0, column=1, sticky="ew", padx=6, pady=6)
        ttk.Button(box, text="Selecionar...", command=self.escolher_pasta).grid(row=0, column=2, padx=6, pady=6)
        box.columnconfigure(1, weight=1)
        acoes = ttk.Frame(aba); acoes.pack(fill="x", padx=14, pady=(0, 6))
        self.carregar = ttk.Button(acoes, text="Carregar pendentes", command=self.carregar_lote); self.carregar.pack(side="left", padx=(0, 6))
        self.processar = ttk.Button(acoes, text="Processar", command=self.processar_lote, state="disabled"); self.processar.pack(side="left", padx=(0, 6))
        self.parar = ttk.Button(acoes, text="Parar", command=self.parar_lote, state="disabled"); self.parar.pack(side="left")
        ttk.Label(aba, textvariable=self.resumo, font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14)
        ttk.Label(aba, textvariable=self.status).pack(anchor="w", padx=14, pady=(2, 6))
        frame = ttk.LabelFrame(aba, text="Boletos (clique nas ações da linha; botão direito abre o menu)")
        frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        cols = ("id", "nosso", "status", "pdf", "site", "link", "mensagem")
        self.tree = ttk.Treeview(frame, columns=cols, show="headings")
        for col, title, width, anchor in (("id", "ID", 70, "w"), ("nosso", "Nosso número", 120, "w"), ("status", "Situação", 210, "w"),
                                          ("pdf", "PDF", 100, "center"), ("site", "Caixa", 110, "center"), ("link", "Link", 100, "center"),
                                          ("mensagem", "Mensagem", 420, "w")):
            self.tree.heading(col, text=title); self.tree.column(col, width=width, anchor=anchor, stretch=(col == "mensagem"))
        self.tree.tag_configure("ok", foreground="#067647")
        self.tree.tag_configure("atencao", foreground="#B54708")
        self.tree.tag_configure("erro", foreground="#B42318")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<ButtonRelease-1>", self._clique_linha)
        self.tree.bind("<Double-1>", lambda _evento: self.abrir_pdf())
        self.tree.bind("<Button-3>", self._menu_linha)
        self.tree.bind("<Motion>", self._cursor_linha)
        self.menu_linha = tk.Menu(self.root, tearoff=0)
        self.menu_linha.add_command(label="Abrir PDF", command=self.abrir_pdf)
        self.menu_linha.add_command(label="Abrir no site da Caixa", command=self.abrir_url)
        self.menu_linha.add_command(label="Copiar link da Caixa", command=self.copiar_url)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview); scroll.pack(side="right", fill="y"); self.tree.configure(yscrollcommand=scroll.set)

    ACOES_LINHA = {"#4": "abrir_pdf", "#5": "abrir_url", "#6": "copiar_url"}

    def _clique_linha(self, evento):
        """Clique numa célula de ação (PDF / Caixa / Link) executa a ação daquela linha."""
        if self.tree.identify_region(evento.x, evento.y) != "cell":
            return
        linha = self.tree.identify_row(evento.y)
        acao = self.ACOES_LINHA.get(self.tree.identify_column(evento.x))
        if not linha or not acao:
            return
        valor = self.tree.set(linha, self.tree["columns"][int(self.tree.identify_column(evento.x)[1:]) - 1])
        if not valor or valor == "—":
            return
        self.tree.selection_set(linha)
        getattr(self, acao)()

    def _menu_linha(self, evento):
        linha = self.tree.identify_row(evento.y)
        if not linha:
            return
        self.tree.selection_set(linha)
        try:
            self.menu_linha.tk_popup(evento.x_root, evento.y_root)
        finally:
            self.menu_linha.grab_release()

    def _cursor_linha(self, evento):
        linha = self.tree.identify_row(evento.y)
        coluna = self.tree.identify_column(evento.x)
        clicavel = False
        if linha and coluna in self.ACOES_LINHA:
            valor = self.tree.set(linha, self.tree["columns"][int(coluna[1:]) - 1])
            clicavel = bool(valor) and valor != "—"
        self.tree.configure(cursor="hand2" if clicavel else "")

    def _build_logs(self, aba):
        """Aba "Logs XML": recupera a URL Caixa de boletos do lote a partir dos XMLs salvos."""
        ttk.Label(aba, text="Use só quando algum boleto do lote ficar como \"aguardando_url\".\n"
                            "Carregue o lote na aba Em lote, escolha a pasta com os arquivos *-caixa-response.xml e clique em Importar.",
                  foreground="#667085", justify="left").pack(anchor="w", padx=14, pady=(12, 4))
        box = ttk.Frame(aba); box.pack(fill="x", padx=8, pady=(4, 4))
        ttk.Label(box, text="Pasta dos logs XML").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(box, textvariable=self.logs_dir).grid(row=0, column=1, sticky="ew", padx=6, pady=6)
        ttk.Button(box, text="Selecionar...", command=self.escolher_logs).grid(row=0, column=2, padx=6, pady=6)
        box.columnconfigure(1, weight=1)
        acoes = ttk.Frame(aba); acoes.pack(fill="x", padx=14, pady=(0, 6))
        ttk.Button(acoes, text="Importar URLs para o lote", command=self.importar_urls_logs).pack(side="left")

    def _build_manual(self, aba):
        """Aba "Manual": link de um boleto da Caixa + pasta de destino. Baixa e abre o PDF sem servidor."""
        self.manual_destino = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Downloads"))
        self.manual_abrir = tk.BooleanVar(value=True)
        box = ttk.Frame(aba); box.pack(fill="x", padx=8, pady=(10, 4))
        ttk.Label(box, text="URL Caixa manual").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        entrada = ttk.Entry(box, textvariable=self.url_manual)
        entrada.grid(row=0, column=1, columnspan=2, sticky="ew", padx=6, pady=6)
        entrada.bind("<Return>", lambda _evento: self.baixar_manual())
        ttk.Label(box, text="Pasta de destino").grid(row=1, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(box, textvariable=self.manual_destino).grid(row=1, column=1, sticky="ew", padx=6, pady=6)
        ttk.Button(box, text="Selecionar...", command=self.escolher_pasta_manual).grid(row=1, column=2, padx=6, pady=6)
        box.columnconfigure(1, weight=1)
        acoes = ttk.Frame(aba); acoes.pack(fill="x", padx=14, pady=(0, 6))
        self.botao_manual = ttk.Button(acoes, text="Baixar PDF", command=self.baixar_manual)
        self.botao_manual.pack(side="left", padx=(0, 6))
        ttk.Checkbutton(acoes, text="Abrir ao terminar", variable=self.manual_abrir).pack(side="left", padx=(0, 18))
        ttk.Button(acoes, text="Abrir PDF", command=self.abrir_pdf_manual).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="Abrir pasta", command=self.abrir_pasta_manual).pack(side="left")
        ttk.Label(aba, text="Exemplo: https://boletoonline.caixa.gov.br/ecobranca/SIGCB/imprimir/0000000/00000000000000000",
                  foreground="#667085").pack(anchor="w", padx=14)
        lista = ttk.LabelFrame(aba, text="Baixados nesta sessão (duplo clique abre)")
        lista.pack(fill="both", expand=True, padx=8, pady=(8, 8))
        self.tree_manual = ttk.Treeview(lista, columns=("hora", "nosso", "arquivo"), show="headings")
        for col, titulo, largura in (("hora", "Hora", 90), ("nosso", "Nosso número", 170), ("arquivo", "Arquivo", 640)):
            self.tree_manual.heading(col, text=titulo); self.tree_manual.column(col, width=largura, anchor="w")
        self.tree_manual.pack(side="left", fill="both", expand=True)
        self.tree_manual.bind("<Double-1>", lambda _evento: self.abrir_pdf_manual())
        barra = ttk.Scrollbar(lista, orient="vertical", command=self.tree_manual.yview)
        barra.pack(side="right", fill="y"); self.tree_manual.configure(yscrollcommand=barra.set)

    def escolher_pasta_manual(self):
        pasta = filedialog.askdirectory(title="Pasta para salvar os PDFs")
        if pasta: self.manual_destino.set(pasta)

    def baixar_manual(self):
        url = self.url_manual.get().strip()
        if not url_permitida(url):
            messagebox.showwarning("Link inválido",
                "Cole o link oficial de impressão da Caixa:\nhttps://boletoonline.caixa.gov.br/ecobranca/SIGCB/imprimir/...")
            return
        pasta = self.manual_destino.get().strip()
        try:
            os.makedirs(pasta, exist_ok=True)
        except OSError as erro:
            messagebox.showerror("Pasta inválida", str(erro)); return
        self.botao_manual.configure(state="disabled")
        self._log("Manual: baixando %s ..." % url)
        threading.Thread(target=self._baixar_manual, args=(url, pasta), daemon=True).start()

    def _baixar_manual(self, url, pasta):
        partes = [p for p in urlparse(url).path.split("/") if p]
        convenio, nosso = partes[-2], partes[-1]
        try:
            pdf = baixar_pdf(url)
            nome = "boleto-manual-%s-%s.pdf" % (convenio, nosso)
            caminho = os.path.join(pasta, nome)
            with open(caminho, "wb") as arquivo:
                arquivo.write(pdf)
            self.events.put(("manual_ok", (nosso, caminho)))
        except Exception as erro:
            self.events.put(("manual_erro", "%s" % erro))

    def _pdf_manual_selecionado(self):
        selecionados = self.tree_manual.selection()
        if not selecionados and self.tree_manual.get_children():
            selecionados = (self.tree_manual.get_children()[0],)
        if not selecionados:
            raise ValueError("Nenhum PDF baixado ainda nesta aba.")
        return str(self.tree_manual.item(selecionados[0], "values")[2])

    def abrir_pdf_manual(self):
        try:
            self._abrir_arquivo(self._pdf_manual_selecionado())
        except ValueError as erro:
            messagebox.showwarning("Abrir PDF", str(erro))

    def abrir_pasta_manual(self):
        self._abrir_arquivo(self.manual_destino.get().strip())

    def _abrir_arquivo(self, caminho):
        try:
            if hasattr(os, "startfile"):
                os.startfile(caminho)  # leitor de PDF / Explorer padrão do Windows
            else:
                webbrowser.open("file://" + os.path.abspath(caminho))
        except OSError as erro:
            messagebox.showerror("Abrir", "Não foi possível abrir: %s" % erro)

    def escolher_pasta(self):
        pasta = filedialog.askdirectory(title="Pasta de destino dos PDFs")
        if pasta:
            self.destino.set(pasta)
            for ident in list(self.items):
                self._row({"id_cobranca": ident})  # atualiza a coluna PDF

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
        self.processar.configure(state="disabled" if running or not self.jobs else "normal")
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
        self.jobs = []; self.processar.configure(state="disabled")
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
        if not self.items:
            messagebox.showwarning("Lote nao carregado", "Clique em Carregar pendentes antes de processar."); return
        if not self.jobs:
            messagebox.showinfo("Nada a processar",
                "Todos os PDFs deste lote já estão no sistema.\n\n"
                "Nada precisa ser feito."); return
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

    def _selected_url(self):
        ident = self._selected_id()
        item = self.items.get(ident, {})
        url = (item.get("download_url") or "").strip()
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

    def _pdf_local(self, ident):
        """PDF local do boleto: o gravado nesta sessão ou o salvo antes na pasta de destino."""
        caminho = str(self.items.get(ident, {}).get("arquivo") or "").strip()
        if caminho and os.path.isfile(caminho):
            return caminho
        destino = self.destino.get().strip()
        if ident and destino and os.path.isdir(destino):
            achados = sorted(glob.glob(os.path.join(destino, "boleto-*-%s.pdf" % glob.escape(ident))),
                             key=os.path.getmtime, reverse=True)
            if achados:
                return achados[0]
        return ""

    def _pdf_local_selecionado(self):
        caminho = self._pdf_local(self._selected_id())
        if not caminho:
            raise ValueError("O PDF deste boleto ainda não foi baixado para a pasta de destino.")
        return caminho

    def abrir_pdf(self):
        """Abre o PDF do boleto; se ainda não existe neste computador, baixa da Caixa e abre.
        Só visualização: não reenvia nada ao sistema."""
        try:
            ident = self._selected_id()
        except ValueError as error:
            messagebox.showwarning("Abrir PDF", str(error)); return
        caminho = self._pdf_local(ident)
        if caminho:
            self._abrir_arquivo(caminho); return
        item = self.items.get(ident, {})
        url = (item.get("download_url") or "").strip()
        if not url_permitida(url):
            messagebox.showwarning("Abrir PDF", "Este boleto ainda não tem o link da Caixa."); return
        pasta = self.destino.get().strip() or os.path.join(os.path.expanduser("~"), "Downloads", "Conexao Caixa")
        try:
            os.makedirs(pasta, exist_ok=True)
        except OSError as erro:
            messagebox.showerror("Pasta inválida", str(erro)); return
        nome = "boleto-%s-%s.pdf" % (item.get("nosso_numero") or ident, ident)
        self._row({"id_cobranca": ident, "mensagem": "Baixando cópia da Caixa para visualizar..."})
        threading.Thread(target=self._baixar_para_ver, args=(ident, url, os.path.join(pasta, nome)), daemon=True).start()

    def _baixar_para_ver(self, ident, url, caminho):
        try:
            pdf = baixar_pdf(url)
            with open(caminho, "wb") as arquivo:
                arquivo.write(pdf)
            self.events.put(("ver_ok", (ident, caminho)))
        except Exception as erro:
            self.events.put(("ver_erro", (ident, explicar_erro(erro))))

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
                elif kind == "loaded":
                    total, pend = data
                    self.processar.configure(state="normal" if pend else "disabled")
                    self.resumo.set("Boletos: %s  |  Já no sistema: %s  |  Falta baixar: %s" % (total, total - pend, pend)
                                    + ("" if pend else "  —  Tudo certo, nada precisa ser feito."))
                    self._log("Lote carregado: %s boleto(s), %s já no sistema, %s para baixar." % (total, total - pend, pend)
                              + ("" if pend else " Nada precisa ser feito."))
                elif kind == "row": self._row(data)
                elif kind == "ver_ok":
                    ident, caminho = data
                    self._row({"id_cobranca": ident, "arquivo": caminho, "mensagem": ""})
                    self._log("Cópia do boleto %s salva em %s" % (ident, caminho))
                    self._abrir_arquivo(caminho)
                elif kind == "ver_erro":
                    ident, motivo = data
                    self._row({"id_cobranca": ident, "mensagem": "Não foi possível baixar a cópia: %s" % motivo})
                    self._log("Boleto %s: não foi possível baixar a cópia: %s" % (ident, motivo))
                elif kind == "manual_ok":
                    nosso, caminho = data
                    linha = self.tree_manual.insert("", 0, values=(time.strftime("%H:%M:%S"), nosso, caminho))
                    self.tree_manual.selection_set(linha)
                    self.botao_manual.configure(state="normal")
                    self._log("Manual: PDF salvo em %s" % caminho)
                    if self.manual_abrir.get(): self._abrir_arquivo(caminho)
                elif kind == "manual_erro":
                    self.botao_manual.configure(state="normal")
                    self._log("Manual: falhou - %s" % data)
                    messagebox.showerror("Baixar PDF", "Não foi possível baixar o boleto:\n%s" % data)
                elif kind == "done":
                    self.jobs = [self.items.get(str(j.get("id_cobranca", "")), j) for j in self.jobs]
                    self.jobs = [j for j in self.jobs if j.get("status") not in ("concluido", "s3_pendente")]
                    self._set_running(False); self._log("Processamento encerrado: %s sucesso(s), %s erro(s)." % data); messagebox.showinfo("Processamento", "Sucessos: %s\nErros: %s" % data)
        except queue.Empty: pass
        self.root.after(100, self._drain)

    def _row(self, item):
        ident = str(item.get("id_cobranca", ""))
        atual = self.items.get(ident, {})
        atual.update(item)
        self.items[ident] = atual
        tem_url = url_permitida((atual.get("download_url") or "").strip())
        texto, cor, orientacao = status_cliente(atual.get("status"))
        pdf_local = self._pdf_local(ident)
        if cor == "ok" and not pdf_local and tem_url:
            orientacao += " Para ver uma cópia, clique em Baixar e abrir."
        mensagem = atual.get("mensagem", "")
        if not mensagem or (cor == "ok" and mensagem in ("Ja confirmado no servidor", "PDF salvo e enviado")):
            mensagem = orientacao
        values = (ident, atual.get("nosso_numero", ""), texto,
                  "Abrir PDF" if pdf_local else ("Baixar e abrir" if tem_url else "—"),
                  "Abrir site" if tem_url else "—",
                  "Copiar link" if tem_url else "—",
                  mensagem)
        if ident in self.rows: self.tree.item(self.rows[ident], values=values, tags=(cor,))
        else: self.rows[ident] = self.tree.insert("", "end", values=values, tags=(cor,))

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
