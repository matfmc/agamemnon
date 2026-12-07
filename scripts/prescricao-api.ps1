# Revisao da prescricao pela API (paga por token, chamada direta). A chave vem de chave-claude.ps1, como no
# lote-caixa.ps1; nada e gravado em disco. Saida na janela e no log UTF-8 em logs\.
#
#   .\scripts\prescricao-api.ps1 -PilotoDe lote1-2026-12-03,lote2-2026-12-03 -N 20      piloto Haiku
#   .\scripts\prescricao-api.ps1 -Rodada <nome>                                           retoma
param(
    [string]$Origem = 'EI CT Itaituba',
    [string]$Modelo = 'haiku',
    [string]$Rodada,
    [string[]]$PilotoDe,
    [int]$N = 20,
    [string]$Effort = 'high',
    [int]$Paralelo = 8,
    [string]$CancelarLote,
    [string[]]$So,
    [int]$MaxTokens = 0,
    [string]$Pasta,
    [string]$ItemChave = 'chave api Claude',
    [string]$CampoChave = 'credential',
    [string]$ItemWorkspace = 'omnius'
)
$raiz = Split-Path -Parent $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
$Host.UI.RawUI.WindowTitle = "Prescricao - API ($Modelo)"
. (Join-Path $PSScriptRoot 'chave-claude.ps1') -ItemChave $ItemChave -CampoChave $CampoChave -ItemWorkspace $ItemWorkspace

Set-Location $raiz
New-Item -ItemType Directory -Force (Join-Path $raiz 'logs') | Out-Null
$log = Join-Path $raiz ("logs\prescricao-api-{0}.log" -f (Get-Date -Format 'yyyy-MM-dd-HHmmss'))
if (-not $env:ANTHROPIC_API_KEY) {
    'Sem chave da API do Claude.' | Tee-Object -Variable m | Write-Host
    Add-Content -LiteralPath $log -Value "$m`ncodigo de saida: 1" -Encoding utf8
    1..5 | ForEach-Object { Start-Sleep -Seconds 1; Write-Host -NoNewline '.' }
    exit 1
}
$argumentos = @('run', 'python', '-m', 'agamemnon.prescricao_api', $Origem, '--modelo', $Modelo, '--n', $N,
                '--effort', $Effort, '--paralelo', $Paralelo)
if ($Pasta) { $argumentos += @('--pasta', $Pasta) }
if ($So) { $argumentos += @('--so') + ($So -join ',' -split ',') }
if ($MaxTokens) { $argumentos += @('--max-tokens', $MaxTokens) }
if ($CancelarLote) { $argumentos += @('--cancelar-lote', $CancelarLote) }
if ($Rodada) { $argumentos += @('--rodada', $Rodada) }
if ($PilotoDe) { $argumentos += @('--piloto-de') + ($PilotoDe -join ',' -split ',') }
& uv @argumentos 2>&1 | ForEach-Object { $l = "$_"; Write-Host $l; Add-Content -LiteralPath $log -Value $l -Encoding utf8 }
$codigo = $LASTEXITCODE
$env:ANTHROPIC_API_KEY = $null
$env:ANTHROPIC_WORKSPACE_ID = $null
Write-Host "codigo de saida: $codigo"
Add-Content -LiteralPath $log -Value "codigo de saida: $codigo" -Encoding utf8
Write-Host -NoNewline "fechando"
1..5 | ForEach-Object { Start-Sleep -Seconds 1; Write-Host -NoNewline '.' }
exit $codigo
