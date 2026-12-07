# Processos de autoria desconhecida pelo modelo (claude -p, pela assinatura do Claude; sem chave de API).
#
#   .\scripts\autoria-caixa.ps1 -Etapa transcrever -Origem 'EI CT Itaituba' -Rodada piloto -Piloto 20 -NovaJanela
#   .\scripts\autoria-caixa.ps1 -Etapa analisar    -Origem 'EI CT Itaituba' -Rodada piloto -Piloto 20 -NovaJanela
#   .\scripts\autoria-caixa.ps1 -Etapa docx        -Origem 'EI CT Itaituba' -Rodada piloto -NovaJanela
#
# -SoArquivo: arquivo com um processo por linha; so esses entram (os demais da lista ficam como estao).
# transcrever: Sonnet, 6 em paralelo (-Paralelo muda). analisar: Opus, um por vez. Nao vai ao SEI.
# Saida ao vivo na janela e no log em UTF-8 (logs\autoria-<etapa>-<hora>.log). Fecha sozinha 5 segundos
# depois de terminar, com o codigo de saida no fim do log.
param(
    [Parameter(Mandatory = $true)][ValidateSet('transcrever', 'analisar', 'docx')][string]$Etapa,
    [Parameter(Mandatory = $true)][string]$Origem,
    [Parameter(Mandatory = $true)][string]$Rodada,
    [int]$Piloto = 0,
    [int]$Paralelo = 0,
    [string]$Pasta,
    [string]$SoArquivo = "",
    [switch]$NovaJanela,
    [switch]$JanelaPropria
)
if (-not $Pasta) {
    # Sem -Pasta: a ultima pasta de salvamento usada (estado\pasta-de-salvamento.txt).
    $lembrete = Join-Path (Split-Path -Parent $PSScriptRoot) 'estado\pasta-de-salvamento.txt'
    if (Test-Path $lembrete) { $Pasta = (Get-Content -LiteralPath $lembrete -Encoding utf8 -TotalCount 1).Trim() }
    if (-not $Pasta) { Write-Host 'Informe a pasta de salvamento com -Pasta.'; exit 1 }
}

$raiz = Split-Path -Parent $PSScriptRoot

if ($NovaJanela) {
    $argumentos = @('-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-JanelaPropria', '-Etapa', $Etapa,
                    '-Origem', "`"$Origem`"", '-Rodada', "`"$Rodada`"", '-Piloto', $Piloto, '-Paralelo', $Paralelo,
                    '-Pasta', "`"$Pasta`"")
    if ($SoArquivo) { $argumentos += @('-SoArquivo', "`"$SoArquivo`"") }
    if (Get-Command wt.exe -ErrorAction SilentlyContinue) {
        Start-Process wt.exe -ArgumentList (@('-w', '0', 'new-tab', '-d', "`"$raiz`"", 'powershell.exe') + $argumentos)
    } else {
        Start-Process powershell.exe -ArgumentList $argumentos -WorkingDirectory $raiz
    }
    return
}

[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
Remove-Item Env:ANTHROPIC_API_KEY, Env:ANTHROPIC_WORKSPACE_ID -ErrorAction SilentlyContinue
$Host.UI.RawUI.WindowTitle = "Autoria desconhecida - $Etapa - $Origem"

Set-Location $raiz
New-Item -ItemType Directory -Force (Join-Path $raiz 'logs') | Out-Null
$log = Join-Path $raiz ("logs\autoria-{0}-{1}.log" -f $Etapa, (Get-Date -Format 'yyyy-MM-dd-HHmmss'))
$argumentos = @('run', 'python', '-m', 'agamemnon.autoria', $Etapa, $Origem, '--rodada', $Rodada, '--pasta', $Pasta)
if ($Piloto) { $argumentos += @('--piloto', $Piloto) }
if ($Paralelo) { $argumentos += @('--paralelo', $Paralelo) }
if ($SoArquivo) { $argumentos += @('--so') + @(Get-Content -LiteralPath $SoArquivo -Encoding utf8 | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }) }

& uv @argumentos 2>&1 | ForEach-Object { $l = "$_"; Write-Host $l; Add-Content -LiteralPath $log -Value $l -Encoding utf8 }
$codigo = $LASTEXITCODE
Write-Host "codigo de saida: $codigo"
Add-Content -LiteralPath $log -Value "codigo de saida: $codigo" -Encoding utf8
Write-Host -NoNewline "fechando"
1..5 | ForEach-Object { Start-Sleep -Seconds 1; Write-Host -NoNewline '.' }
exit $codigo
