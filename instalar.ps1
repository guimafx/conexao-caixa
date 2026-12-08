# Cria o atalho "Conexao Caixa - PDFs" na Area de Trabalho.
# Uso: clique com o botao direito neste arquivo > "Executar com o PowerShell".
$ErrorActionPreference = 'Stop'

$app = Join-Path $PSScriptRoot 'gestor-pdf-caixa.pyw'
$core = Join-Path $PSScriptRoot 'pdf_caixa_local_core_v2.py'
foreach ($f in @($app, $core)) {
    if (-not (Test-Path -LiteralPath $f)) { throw "Arquivo nao encontrado: $f" }
}

$pythonw  = Get-Command pythonw.exe -ErrorAction SilentlyContinue
$launcher = Get-Command pyw.exe -ErrorAction SilentlyContinue
if ($pythonw) {
    $target = $pythonw.Source; $arguments = '"' + $app + '"'
} elseif ($launcher) {
    $target = $launcher.Source; $arguments = '-3 "' + $app + '"'
} else {
    throw 'Python 3 nao encontrado. Instale pelo python.org marcando "Add python.exe to PATH" e rode este instalador de novo.'
}

$desktop = [Environment]::GetFolderPath('Desktop')
$atalho = Join-Path $desktop 'Conexao Caixa - PDFs.lnk'
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($atalho)
$s.TargetPath = $target
$s.Arguments = $arguments
$s.WorkingDirectory = $PSScriptRoot
$s.Description = 'GestorConta - download local dos PDFs de boletos Caixa'
$s.IconLocation = $target + ',0'
$s.Save()

Write-Host ''
Write-Host "Pronto. Atalho criado em: $atalho"
Write-Host 'Abra o atalho, cole a URL do ticket gerada no GestorConta e clique em "Carregar pendentes" e depois "Processar".'
Write-Host ''
Read-Host 'Pressione Enter para fechar'
