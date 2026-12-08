# Conexão Caixa — download local dos PDFs de boletos

Aplicativo interno do GestorConta. Ele baixa, **pela internet do seu computador**, o PDF dos boletos Caixa (SIGCB) de um lote e devolve cada arquivo ao sistema que gerou o ticket.

O servidor já registra e consulta os boletos na Caixa, mas não consegue baixar o PDF. Este app faz só essa parte.

## Instalar (uma vez)

1. Baixe este repositório: botão verde **Code → Download ZIP**.
2. Extraia numa **pasta fixa** (ex.: `C:\ConexaoCaixa`). Não use a pasta Downloads: se ela for limpa, o atalho para de funcionar.
3. Dê **dois cliques em `INSTALAR.cmd`**.

O instalador faz tudo sozinho:

- verifica se o computador tem **Python 3**; se não tiver, instala a versão oficial (python.org), só para o seu usuário, sem pedir senha de administrador;
- cria o atalho **Conexao Caixa - PDFs** na Área de Trabalho;
- abre o aplicativo.

Nas próximas vezes, é só usar o atalho.

> Se o Windows mostrar "O Windows protegeu o computador", clique em **Mais informações → Executar assim mesmo**.

## Usar

1. No sistema, abra o lote e gere a **URL de extração de PDFs** (formato `https://.../lotedownboletos/adminextracaopdf/.../ticket/...`).
2. Abra o atalho **Conexão Caixa - PDFs** e cole a URL no primeiro campo.
3. Escolha a **pasta local de destino** (uma cópia de cada PDF fica nela).
4. Clique em **Carregar pendentes** e depois em **Processar**.

O app baixa um boleto por vez e mostra o andamento na lista. Pode clicar em **Parar** a qualquer momento; o que não terminou volta para a fila em até 5 minutos.

## Bom saber

- **Se o app não abrir**, veja o arquivo `conexao-caixa-erro.log` na pasta do app e envie ao suporte.

- **O ticket vale 1 hora.** Se der erro de autorização, gere uma URL nova no sistema.
- **O app não guarda endereço nenhum.** O servidor vem só da URL do ticket. Ao carregar, o app mostra esse endereço e pede para você confirmar que é o sistema da sua empresa.
- Só aceita conexão HTTPS. Os PDFs são baixados apenas de `boletoonline.caixa.gov.br`, o site público da Caixa.
- Não há senha, chave nem endereço de servidor neste código. O acesso depende do ticket temporário, que só um usuário logado no sistema consegue gerar.

## Arquivos

| Arquivo | Para que serve |
|---|---|
| `gestor-pdf-caixa.pyw` | O aplicativo (janela) |
| `pdf_caixa_local_core_v2.py` | Comunicação com o sistema e a Caixa (precisa ficar na mesma pasta) |
| `INSTALAR.cmd` | Dois cliques: instala o que faltar, cria o atalho e abre o app |
| `instalar.ps1` | Script usado pelo `INSTALAR.cmd` |
