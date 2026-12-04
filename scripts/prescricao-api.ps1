# Revisao da prescricao pela API (paga por token, chamada direta). A chave vem do 1Password, como no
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
    [string]$Pasta = 'C:\Agamemnon\Agamemnon-dados',
    [string]$ItemChave = 'chave api Claude',
    [string]$CampoChave = 'credential',
    [string]$ItemWorkspace = 'omnius'
)
$raiz = Split-Path -Parent $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
$Host.UI.RawUI.WindowTitle = "Prescricao - API ($Modelo)"
$xml = Join-Path $env:USERPROFILE '.op-agentes.xml'
if (Test-Path $xml) { $env:OP_SERVICE_ACCOUNT_TOKEN = [Net.NetworkCredential]::new('', (Import-Clixml $xml)).Password }
$env:ANTHROPIC_API_KEY = op read "op://Desenvolvimento/$ItemChave/$CampoChave"
$env:ANTHROPIC_WORKSPACE_ID = op read "op://Desenvolvimento/$ItemWorkspace/dev/ANTHROPIC_WORKSPACE_ID"

Set-Location $raiz
New-Item -ItemType Directory -Force (Join-Path $raiz 'logs') | Out-Null
$log = Join-Path $raiz ("logs\prescricao-api-{0}.log" -f (Get-Date -Format 'yyyy-MM-dd-HHmmss'))
if (-not $env:ANTHROPIC_API_KEY -or -not $env:ANTHROPIC_WORKSPACE_ID) {
    'Nao consegui ler a chave no 1Password.' | Tee-Object -Variable m | Write-Host
    Add-Content -LiteralPath $log -Value "$m`ncodigo de saida: 1" -Encoding utf8
    1..5 | ForEach-Object { Start-Sleep -Seconds 1; Write-Host -NoNewline '.' }
    exit 1
}
$argumentos = @('run', 'python', '-m', 'agamemnon.prescricao_api', $Origem, '--modelo', $Modelo, '--n', $N,
                '--effort', $Effort, '--pasta', $Pasta, '--paralelo', $Paralelo)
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
