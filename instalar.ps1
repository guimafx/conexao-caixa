# Conexao Caixa - instalador
# 1) verifica se o Python 3 existe; se nao existir, instala (so para este usuario)
# 2) cria o atalho "Conexao Caixa - PDFs" na Area de Trabalho
# 3) abre o aplicativo
# Normalmente e chamado pelo INSTALAR.cmd (dois cliques).
$ErrorActionPreference = 'Stop'
$PythonVersao = '3.12.8'

function Escrever($texto) { Write-Host $texto }

function Encontrar-Pythonw {
    $candidatos = @()
    foreach ($nome in @('pythonw.exe')) {
        $cmd = Get-Command $nome -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notlike '*WindowsApps*') { $candidatos += $cmd.Source }
    }
    $base = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    if (Test-Path $base) {
        $candidatos += Get-ChildItem $base -Directory -Filter 'Python3*' |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName 'pythonw.exe' }
    }
    foreach ($raiz in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if ($raiz -and (Test-Path $raiz)) {
            $candidatos += Get-ChildItem $raiz -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending |
                ForEach-Object { Join-Path $_.FullName 'pythonw.exe' }
        }
    }
    foreach ($c in $candidatos) {
        if (-not (Test-Path -LiteralPath $c)) { continue }
        $python = Join-Path (Split-Path $c) 'python.exe'
        # Precisa ser Python 3 com tkinter (a janela do app).
        & $python -c "import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 8) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { return $c }
    }
    return $null
}

function Instalar-Python {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if ($winget) {
        Escrever 'Instalando o Python pelo winget (pode levar alguns minutos)...'
        & $winget.Source install -e --id Python.Python.3.12 --scope user --silent `
            --accept-package-agreements --accept-source-agreements | Out-Host
        if (Encontrar-Pythonw) { return }
        Escrever 'O winget nao concluiu; tentando pelo instalador oficial do python.org...'
    }
    $arq = if ([Environment]::Is64BitOperatingSystem) { 'amd64' } else { '' }
    $nome = if ($arq) { "python-$PythonVersao-$arq.exe" } else { "python-$PythonVersao.exe" }
    $url = "https://www.python.org/ftp/python/$PythonVersao/$nome"
    $destino = Join-Path $env:TEMP $nome
    Escrever "Baixando $url ..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $destino -UseBasicParsing
    $assinatura = Get-AuthenticodeSignature -FilePath $destino
    if ($assinatura.Status -ne 'Valid' -or $assinatura.SignerCertificate.Subject -notlike '*Python Software Foundation*') {
        Remove-Item $destino -Force -ErrorAction SilentlyContinue
        throw 'O instalador baixado nao tem a assinatura oficial da Python Software Foundation. Instalacao cancelada.'
    }
    Escrever 'Instalando o Python (somente para este usuario, sem senha de administrador)...'
    $p = Start-Process -FilePath $destino -Wait -PassThru -ArgumentList @(
        '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1',
        'Include_tcltk=1', 'Include_test=0', 'Shortcuts=0'
    )
    Remove-Item $destino -Force -ErrorAction SilentlyContinue
    if ($p.ExitCode -ne 0) { throw "O instalador do Python terminou com erro ($($p.ExitCode))." }
}

try {
    $app = Join-Path $PSScriptRoot 'gestor-pdf-caixa.pyw'
    $core = Join-Path $PSScriptRoot 'pdf_caixa_local_core_v2.py'
    foreach ($f in @($app, $core)) {
        if (-not (Test-Path -LiteralPath $f)) { throw "Arquivo nao encontrado: $f" }
    }

    Escrever '1/3 Verificando o Python...'
    $pythonw = Encontrar-Pythonw
    if ($pythonw) {
        Escrever "    Python encontrado: $pythonw"
    } else {
        Escrever '    Python nao encontrado.'
        Instalar-Python
        $pythonw = Encontrar-Pythonw
        if (-not $pythonw) { throw 'O Python foi instalado, mas nao foi encontrado. Feche esta janela e rode o INSTALAR.cmd de novo.' }
        Escrever "    Python instalado: $pythonw"
    }

    Escrever '2/3 Criando o atalho na Area de Trabalho...'
    $desktop = [Environment]::GetFolderPath('Desktop')
    $atalho = Join-Path $desktop 'Conexao Caixa - PDFs.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($atalho)
    $s.TargetPath = $pythonw
    $s.Arguments = '"' + $app + '"'
    $s.WorkingDirectory = $PSScriptRoot
    $s.Description = 'Conexao Caixa - download local dos PDFs de boletos'
    $s.IconLocation = $pythonw + ',0'
    $s.Save()
    Escrever "    Atalho: $atalho"

    Escrever '3/3 Abrindo o aplicativo...'
    Start-Process -FilePath $pythonw -ArgumentList ('"' + $app + '"') -WorkingDirectory $PSScriptRoot
    Escrever ''
    Escrever 'Pronto. Nas proximas vezes, use o atalho "Conexao Caixa - PDFs" da Area de Trabalho.'
} catch {
    Escrever ''
    Escrever ('ERRO: ' + $_.Exception.Message)
    Escrever 'Tire um print desta janela e envie ao suporte.'
    Read-Host 'Pressione Enter para fechar'
    exit 1
}
Start-Sleep -Seconds 4
