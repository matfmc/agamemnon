# Baixa TODOS os documentos dos processos com mais documentos de uma caixa, numa aba propria,
# e cataloga o que veio (tipo, tamanho, se tem texto, se precisa de OCR).
#
#   .\scripts\documentos-caixa.ps1 -Origem 'EI CT Itaituba' -Top 2 -NovaJanela     piloto
#   .\scripts\documentos-caixa.ps1 -Origem 'EI CT Itaituba' -Top 50 -NovaJanela    os 50 maiores
#
# -Origem e a caixa de onde vieram as arvores (rode antes o arvores-caixa.ps1). A navegacao no SEI
# e pela caixa padrao do Agamemnon (Auto de Infracao), a nao ser que -Caixa peca outra. Documento
# sem acesso nao e tentado em outras caixas. Sao 8 sessoes do SEI, a nao ser que -Paralelo peca outro numero.
# A rodada e retomavel: o que ja foi baixado nao volta ao SEI.
param(
    [Parameter(Mandatory = $true)][string]$Origem,
    [string]$Caixa,
    [int]$Top = 50,
    [int]$Paralelo = 0,
    [string]$Pasta,
    [string]$Inacessiveis,
    [switch]$NovaJanela,
    [switch]$JanelaPropria
)

$raiz = Split-Path -Parent $PSScriptRoot

if ($NovaJanela) {
    $argumentos = @('-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-JanelaPropria', '-Origem', "`"$Origem`"",
                    '-Top', $Top, '-Paralelo', $Paralelo)
    if ($Caixa) { $argumentos += @('-Caixa', "`"$Caixa`"") }
    if ($Pasta) { $argumentos += @('-Pasta', "`"$Pasta`"") }
    if ($Inacessiveis) { $argumentos += @('-Inacessiveis', "`"$Inacessiveis`"") }
    # Abre como aba do Windows Terminal (na janela dele que ja estiver aberta); sem ele, janela comum.
    if (Get-Command wt.exe -ErrorAction SilentlyContinue) {
        Start-Process wt.exe -ArgumentList (@('-w', '0', 'new-tab', '-d', "`"$raiz`"", 'powershell.exe') + $argumentos)
    } else {
        Start-Process powershell.exe -ArgumentList $argumentos -WorkingDirectory $raiz
    }
    return
}

$Host.UI.RawUI.WindowTitle = "NAO FECHAR - Agamemnon: documentos da caixa $Origem"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
Remove-Item Env:NO_COLOR -ErrorAction SilentlyContinue

Set-Location $raiz
$argumentos = @('run', 'python', '-m', 'agamemnon.documentos', $Origem, '--top', $Top)
if ($Paralelo) { $argumentos += @('--paralelo', $Paralelo) }
if ($Caixa) { $argumentos += @('--caixa', $Caixa) }
if ($Pasta) { $argumentos += @('--pasta', $Pasta) }
if ($Inacessiveis) { $argumentos += @('--inacessiveis', $Inacessiveis) }
& uv @argumentos
$codigo = $LASTEXITCODE
$Host.UI.RawUI.WindowTitle = if ($codigo -eq 0) { "TERMINOU - Agamemnon: documentos da caixa $Origem" } else { "PAROU COM ERRO - Agamemnon: documentos da caixa $Origem" }
if ($JanelaPropria) {
    # Aba aberta por -NovaJanela: fecha sozinha 5 s depois de terminar bem. Com erro, fica
    # aberta ate alguem ler e apertar Enter.
    if ($codigo -eq 0) {
        Write-Host ''
        Write-Host 'Terminou. Esta aba fecha sozinha em 5 segundos.'
        Start-Sleep -Seconds 5
    } else {
        Write-Host ''
        Read-Host 'Parou com erro. Leia acima e aperte Enter para fechar' | Out-Null
    }
}
exit $codigo
