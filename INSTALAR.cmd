@echo off
rem Conexao Caixa - de dois cliques neste arquivo.
rem Verifica/instala o Python, cria o atalho na Area de Trabalho e abre o app.
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
