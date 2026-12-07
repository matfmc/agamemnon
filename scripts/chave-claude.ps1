# Carrega a chave da API do Claude so para o processo atual (nada e gravado em disco).
# Usado com ponto pelos scripts que chamam a API paga: . (Join-Path $PSScriptRoot 'chave-claude.ps1')
#
# Ordem:
#   1. ANTHROPIC_API_KEY ja definida no ambiente: usa como esta.
#   2. 1Password (cofre Desenvolvimento), se o comando `op` existir e responder.
#   3. Pede na janela, sem mostrar o que e digitado. Nunca no chat.
# ANTHROPIC_WORKSPACE_ID e opcional: sem ela, o gasto cai no workspace padrao da chave.
param(
    [string]$ItemChave = 'chave api Claude',
    [string]$CampoChave = 'credential',
    [string]$ItemWorkspace = 'omnius'
)

if (-not $env:ANTHROPIC_API_KEY -and (Get-Command op -ErrorAction SilentlyContinue)) {
    $xml = Join-Path $env:USERPROFILE '.op-agentes.xml'
    if (Test-Path $xml) {
        $env:OP_SERVICE_ACCOUNT_TOKEN = [Net.NetworkCredential]::new('', (Import-Clixml $xml)).Password
    }
    $env:ANTHROPIC_API_KEY = op read "op://Desenvolvimento/$ItemChave/$CampoChave" 2>$null
    if (-not $env:ANTHROPIC_WORKSPACE_ID) {
        $env:ANTHROPIC_WORKSPACE_ID = op read "op://Desenvolvimento/$ItemWorkspace/dev/ANTHROPIC_WORKSPACE_ID" 2>$null
    }
}

if (-not $env:ANTHROPIC_API_KEY) {
    Write-Host 'Chave da API do Claude (console.anthropic.com > API Keys). O texto nao aparece ao digitar.'
    $segura = Read-Host -Prompt 'ANTHROPIC_API_KEY' -AsSecureString
    $env:ANTHROPIC_API_KEY = [Net.NetworkCredential]::new('', $segura).Password
}

if (-not $env:ANTHROPIC_API_KEY) {
    Write-Host 'Sem chave da API do Claude. Nada foi feito.'
    exit 1
}
