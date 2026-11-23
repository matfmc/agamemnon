# Baixa o historico completo (andamentos) de todos os processos de uma caixa, numa janela propria.
#
#   .\scripts\historicos-caixa.ps1 -Origem 'EI CT Itaituba' -Limite 20 -NovaJanela    piloto
#   .\scripts\historicos-caixa.ps1 -Origem 'EI CT Itaituba' -NovaJanela               todos
#
# -Origem e a caixa de onde veio a lista (rode antes o listar-caixa.ps1). A navegacao no SEI e pela
# caixa padrao do Agamemnon (Auto de Infracao), a nao ser que -Caixa peca outra.
# -Atualizar baixa tudo de novo (mesmo o que ja existe) e a rodada diz o que mudou desde a coleta anterior.
# A rodada e retomavel: o que ja tem historico nao volta ao SEI. Tem CPF e nome de servidores: fica so na pasta de dados.
param(
    [Parameter(Mandatory = $true)][string]$Origem,
    [string]$Caixa,
    [int]$Limite = 0,
    [int]$Paralelo = 8,
    [string]$Pasta,
    [switch]$Atualizar,
    [switch]$NovaJanela,
    [switch]$JanelaPropria
)

$raiz = Split-Path -Parent $PSScriptRoot

if ($NovaJanela) {
    $argumentos = @('-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-JanelaPropria', '-Origem', "`"$Origem`"",
                    '-Limite', $Limite, '-Paralelo', $Paralelo)
    if ($Caixa) { $argumentos += @('-Caixa', "`"$Caixa`"") }
    if ($Pasta) { $argumentos += @('-Pasta', "`"$Pasta`"") }
    if ($Atualizar) { $argumentos += '-Atualizar' }
    # Abre como aba do Windows Terminal (na janela dele que ja estiver aberta); sem ele, janela comum.
    if (Get-Command wt.exe -ErrorAction SilentlyContinue) {
        Start-Process wt.exe -ArgumentList (@('-w', '0', 'new-tab', '-d', "`"$raiz`"", 'powershell.exe') + $argumentos)
    } else {
        Start-Process powershell.exe -ArgumentList $argumentos -WorkingDirectory $raiz
    }
    return
}

$Host.UI.RawUI.WindowTitle = "NAO FECHAR - Agamemnon: historicos da caixa $Origem"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
Remove-Item Env:NO_COLOR -ErrorAction SilentlyContinue

Set-Location $raiz
$argumentos = @('run', 'python', '-m', 'agamemnon.historicos', $Origem, '--paralelo', $Paralelo)
if ($Limite) { $argumentos += @('--limite', $Limite) }
if ($Caixa) { $argumentos += @('--caixa', $Caixa) }
if ($Pasta) { $argumentos += @('--pasta', $Pasta) }
if ($Atualizar) { $argumentos += '--atualizar' }
& uv @argumentos
$codigo = $LASTEXITCODE
$Host.UI.RawUI.WindowTitle = if ($codigo -eq 0) { "TERMINOU - Agamemnon: historicos da caixa $Origem" } else { "PAROU COM ERRO - Agamemnon: historicos da caixa $Origem" }
if ($JanelaPropria) {
    # Janela aberta por -NovaJanela: fecha sozinha 5 s depois de terminar bem. Com erro, fica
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
