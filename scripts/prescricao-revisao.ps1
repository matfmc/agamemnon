# Revisao da prescricao pelo Sonnet (claude -p, pela assinatura do Claude; sem chave de API).
#
#   .\scripts\prescricao-revisao.ps1 -Planilha <consolidado.xlsx> -Piloto 20
#   .\scripts\prescricao-revisao.ps1 -Planilha <consolidado.xlsx> -Rodada <nome>      retoma
#
# Saida ao vivo na janela e no log em UTF-8 (logs\prescricao-revisao-<hora>.log). Fecha sozinha
# 5 segundos depois de terminar, com o codigo de saida no fim do log.
param(
    [Parameter(Mandatory = $true)][string]$Planilha,
    [string]$Origem = 'EI CT Itaituba',
    [string]$Rodada,
    [int]$Piloto = 0,
    [int]$Paralelo = 8,
    [int]$Lote = 1,
    [int]$Pausas = 6,
    [string]$Pasta
)
if (-not $Pasta) {
    # Sem -Pasta: a ultima pasta de salvamento usada (estado\pasta-de-salvamento.txt).
    $lembrete = Join-Path (Split-Path -Parent $PSScriptRoot) 'estado\pasta-de-salvamento.txt'
    if (Test-Path $lembrete) { $Pasta = (Get-Content -LiteralPath $lembrete -Encoding utf8 -TotalCount 1).Trim() }
    if (-not $Pasta) { Write-Host 'Informe a pasta de salvamento com -Pasta.'; exit 1 }
}

$raiz = Split-Path -Parent $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
Remove-Item Env:ANTHROPIC_API_KEY, Env:ANTHROPIC_WORKSPACE_ID -ErrorAction SilentlyContinue
$Host.UI.RawUI.WindowTitle = "Prescricao - revisao Sonnet"

Set-Location $raiz
New-Item -ItemType Directory -Force (Join-Path $raiz 'logs') | Out-Null
$log = Join-Path $raiz ("logs\prescricao-revisao-{0}.log" -f (Get-Date -Format 'yyyy-MM-dd-HHmmss'))
$argumentos = @('run', 'python', '-m', 'agamemnon.prescricao_revisao', $Origem, '--planilha', $Planilha,
                '--paralelo', $Paralelo, '--pasta', $Pasta, '--lote', $Lote, '--pausas', $Pausas)
if ($Rodada) { $argumentos += @('--rodada', $Rodada) }
if ($Piloto) { $argumentos += @('--piloto', $Piloto) }

& uv @argumentos 2>&1 | ForEach-Object { $l = "$_"; Write-Host $l; Add-Content -LiteralPath $log -Value $l -Encoding utf8 }
$codigo = $LASTEXITCODE
Write-Host "codigo de saida: $codigo"
Add-Content -LiteralPath $log -Value "codigo de saida: $codigo" -Encoding utf8
Write-Host -NoNewline "fechando"
1..5 | ForEach-Object { Start-Sleep -Seconds 1; Write-Host -NoNewline '.' }
exit $codigo
