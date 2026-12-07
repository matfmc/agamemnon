# Analise de prescricao da caixa, com leitura dos documentos decisivos pelo modelo (Batch API).
#
#   .\scripts\prescricao-caixa.ps1 -Origem 'EI CT Itaituba' -Orcamento 5          le os decisivos
#   .\scripts\prescricao-caixa.ps1 -Origem 'EI CT Itaituba' -Rodada <nome>        retoma
#
# A chave vem de scripts\chave-claude.ps1, como no lote-caixa.ps1. Nada e gravado em disco.
param(
    [Parameter(Mandatory = $true)][string]$Origem,
    [string]$Rodada,
    [double]$Orcamento = 0,
    [string]$Pasta,
    [string]$ItemChave = 'chave api Claude',
    [string]$CampoChave = 'credential',
    [string]$ItemWorkspace = 'omnius'
)

$raiz = Split-Path -Parent $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'

. (Join-Path $PSScriptRoot 'chave-claude.ps1') -ItemChave $ItemChave -CampoChave $CampoChave -ItemWorkspace $ItemWorkspace

Set-Location $raiz
$argumentos = @('run', 'python', '-m', 'agamemnon.prescricao', $Origem, '--ler')
if ($Rodada) { $argumentos += @('--rodada', $Rodada) }
if ($Orcamento) { $argumentos += @('--orcamento', $Orcamento.ToString([Globalization.CultureInfo]::InvariantCulture)) }
if ($Pasta) { $argumentos += @('--pasta', $Pasta) }
& uv @argumentos
$codigo = $LASTEXITCODE
$env:ANTHROPIC_API_KEY = $null
$env:ANTHROPIC_WORKSPACE_ID = $null
exit $codigo
