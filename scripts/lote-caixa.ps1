# Respostas do formulario pelo modelo (Message Batches API), sem ir ao SEI. Acompanhe pelo Corrin.
#
#   .\scripts\lote-caixa.ps1 -Origem 'EI CT Itaituba' -Piloto 20 -Desde 2022                 piloto
#   .\scripts\lote-caixa.ps1 -Origem 'EI CT Itaituba' -Todos -Desde 2022 -Orcamento 90       escopo inteiro, com teto de gasto
#   .\scripts\lote-caixa.ps1 -Origem 'EI CT Itaituba' -Piloto 20 -Ate 2021 -SoFiscalizacao   piloto nos antigos
#   .\scripts\lote-caixa.ps1 -Origem 'EI CT Itaituba' -Rodada <nome>      retoma uma rodada
#
# A chave vem do 1Password (cofre Desenvolvimento): o item 'chave api Claude' e o workspace do
# item 'omnius'. Nada e gravado em disco; as variaveis valem so para este processo.
param(
    [Parameter(Mandatory = $true)][string]$Origem,
    [int]$Piloto = 0,
    [switch]$Todos,
    [string]$Rodada,
    [int]$Desde = 0,
    [int]$Ate = 0,
    [switch]$SoFiscalizacao,
    [switch]$ReforcadaSonnet,
    [switch]$RevisaoEnxuta,
    [double]$Orcamento = 0,
    [string]$Pasta,
    [string]$ItemChave = 'chave api Claude',
    [string]$CampoChave = 'credential',
    [string]$ItemWorkspace = 'omnius'
)

$raiz = Split-Path -Parent $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'

$xml = Join-Path $env:USERPROFILE '.op-agentes.xml'
if (Test-Path $xml) {
    $env:OP_SERVICE_ACCOUNT_TOKEN = [Net.NetworkCredential]::new('', (Import-Clixml $xml)).Password
}
$env:ANTHROPIC_API_KEY = op read "op://Desenvolvimento/$ItemChave/$CampoChave"
$env:ANTHROPIC_WORKSPACE_ID = op read "op://Desenvolvimento/$ItemWorkspace/dev/ANTHROPIC_WORKSPACE_ID"
if (-not $env:ANTHROPIC_API_KEY -or -not $env:ANTHROPIC_WORKSPACE_ID) { Write-Host 'Nao consegui ler a chave no 1Password.'; exit 1 }

Set-Location $raiz
$argumentos = @('run', 'python', '-m', 'agamemnon.lote', $Origem)
if ($Piloto) { $argumentos += @('--piloto', $Piloto) }
if ($Todos) { $argumentos += '--todos' }
if ($Rodada) { $argumentos += @('--rodada', $Rodada) }
if ($Desde) { $argumentos += @('--desde', $Desde) }
if ($Ate) { $argumentos += @('--ate', $Ate) }
if ($SoFiscalizacao) { $argumentos += '--so-fiscalizacao' }
if ($ReforcadaSonnet) { $argumentos += '--reforcada-sonnet' }
if ($RevisaoEnxuta) { $argumentos += '--revisao-enxuta' }
if ($Orcamento) { $argumentos += @('--orcamento', $Orcamento.ToString([Globalization.CultureInfo]::InvariantCulture)) }
if ($Pasta) { $argumentos += @('--pasta', $Pasta) }
& uv @argumentos
$codigo = $LASTEXITCODE
$env:ANTHROPIC_API_KEY = $null
$env:ANTHROPIC_WORKSPACE_ID = $null
exit $codigo
