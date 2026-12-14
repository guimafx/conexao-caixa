# Conexão Caixa

Baixa os PDFs dos boletos Caixa pela internet do seu computador.

## 1. Instale o Python (só na primeira vez)

Abra o **PowerShell** e cole:

```powershell
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
```

Espere terminar.

## 2. Abra o aplicativo

Baixe este repositório (**Code → Download ZIP**), extraia e dê **dois cliques em `gestor-pdf-caixa.pyw`**.

A versão aparece no título da janela e no rodapé.

- **Aba Automático** (já abre ligada): cole a URL do ticket no topo e deixe a janela aberta. A cada minuto o aplicativo busca os boletos novos, baixa da Caixa e envia ao sistema. Na primeira vez ele pede para confirmar o endereço do servidor.
- **Aba Em lote** (para processar à mão, com a sincronização automática desligada): cole a URL do ticket (no topo), clique em **Carregar pendentes** e depois em **Processar**. Em cada linha, clique em **Abrir PDF**, **Abrir site** ou **Copiar link** (ou use o botão direito).
- **Aba Manual**: cole a URL da Caixa de um boleto, escolha a pasta de destino e clique em **Baixar PDF**.

- **Aba Logs XML** (raramente): recupera a URL Caixa de boletos que ficaram como `aguardando_url`.

O PDF abre no leitor padrão do Windows (Edge já serve); não precisa instalar nada.
