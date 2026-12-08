# Conexão Caixa — download local dos PDFs de boletos

Aplicativo interno do GestorConta. Ele baixa, **pela internet do seu computador**, o PDF dos boletos Caixa (SIGCB) de um lote e devolve cada arquivo ao sistema que gerou o ticket.

O servidor já registra e consulta os boletos na Caixa, mas não consegue baixar o PDF. Este app faz só essa parte.

## O que você precisa

- Windows com **Python 3** (python.org → Downloads). Na instalação, marque **"Add python.exe to PATH"**.
- Acesso ao sistema, para gerar a URL do ticket do lote.

Nenhuma biblioteca extra: o app usa só o que já vem com o Python.

## Instalar (uma vez)

1. Baixe este repositório: botão verde **Code → Download ZIP** e extraia numa pasta fixa (ex.: `C:\ConexaoCaixa`).
2. Clique com o botão direito em `instalar.ps1` → **Executar com o PowerShell**.
3. Aparece o atalho **Conexão Caixa - PDFs** na Área de Trabalho.

> Se o Windows bloquear o script, abra o PowerShell na pasta e rode:
> `powershell -ExecutionPolicy Bypass -File .\instalar.ps1`
>
> Sem instalador: dê dois cliques em `gestor-pdf-caixa.pyw`.

## Usar

1. No sistema, abra o lote e gere a **URL de extração de PDFs** (formato `https://.../lotedownboletos/adminextracaopdf/.../ticket/...`).
2. Abra o atalho **Conexão Caixa - PDFs** e cole a URL no primeiro campo.
3. Escolha a **pasta local de destino** (uma cópia de cada PDF fica nela).
4. Clique em **Carregar pendentes** e depois em **Processar**.

O app baixa um boleto por vez e mostra o andamento na lista. Pode clicar em **Parar** a qualquer momento; o que não terminou volta para a fila em até 5 minutos.

## Bom saber

- **O ticket vale 1 hora.** Se der erro de autorização, gere uma URL nova no sistema.
- **O app não guarda endereço nenhum.** O servidor vem só da URL do ticket. Ao carregar, o app mostra esse endereço e pede para você confirmar que é o sistema da sua empresa.
- Só aceita conexão HTTPS. Os PDFs são baixados apenas de `boletoonline.caixa.gov.br`, o site público da Caixa.
- Não há senha, chave nem endereço de servidor neste código. O acesso depende do ticket temporário, que só um usuário logado no sistema consegue gerar.

## Arquivos

| Arquivo | Para que serve |
|---|---|
| `gestor-pdf-caixa.pyw` | O aplicativo (janela) |
| `pdf_caixa_local_core_v2.py` | Comunicação com o sistema e a Caixa (precisa ficar na mesma pasta) |
| `instalar.ps1` | Cria o atalho na Área de Trabalho |
