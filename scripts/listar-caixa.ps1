# Lista os processos abertos numa caixa do SEI e grava o CSV, numa janela propria com o painel.
#
#   .\scripts\listar-caixa.ps1 -Caixa 'EI CT Itaituba'
#   .\scripts\listar-caixa.ps1 -Caixa 'EI CT Itaituba' -Esperado 1983
#
# Sem -Caixa, usa a caixa padrao do Agamemnon (Auto de Infracao). Nao abre processo nenhum.
# No comeco o programa pede a pasta de salvamento (Enter mantem a ultima); -Pasta responde por voce.
# Se o .env do Omnius nao tiver o login do SEI, o Omnius pede usuario e senha nesta janela.
param(
    [string]$Caixa,
    [int]$Esperado = 0,
    [string]$Pasta,
    [switch]$NovaJanela
)

$raiz = Split-Path -Parent $PSScriptRoot

if ($NovaJanela) {
    # conhost: o console classico aceita o tamanho de janela pedido abaixo (o painel tem ~34 linhas).
    $argumentos = @('powershell.exe', '-NoExit', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    if ($Caixa) { $argumentos += @('-Caixa', "`"$Caixa`"") }
    if ($Esperado) { $argumentos += @('-Esperado', $Esperado) }
    if ($Pasta) { $argumentos += @('-Pasta', "`"$Pasta`"") }
    Start-Process conhost.exe -ArgumentList $argumentos -WorkingDirectory $raiz
    return
}

$nome = if ($Caixa) { $Caixa } else { 'caixa padrao' }
$Host.UI.RawUI.WindowTitle = "NAO FECHAR - Agamemnon: lista $nome"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
# Quem abre esta janela pode ter desligado as cores (NO_COLOR); o painel precisa delas.
Remove-Item Env:NO_COLOR -ErrorAction SilentlyContinue
try {
    $tamanho = $Host.UI.RawUI.WindowSize
    if ($tamanho.Width -lt 110 -or $tamanho.Height -lt 38) {
        $buffer = $Host.UI.RawUI.BufferSize
        $buffer.Width = [Math]::Max($buffer.Width, 110)
        $Host.UI.RawUI.BufferSize = $buffer
        $tamanho.Width = [Math]::Max($tamanho.Width, 110)
        $tamanho.Height = [Math]::Max($tamanho.Height, 38)
        $Host.UI.RawUI.WindowSize = $tamanho
    }
} catch { }

Set-Location $raiz
$argumentos = @('run', 'python', '-m', 'agamemnon.caixa')
if ($Caixa) { $argumentos += $Caixa }
if ($Esperado) { $argumentos += @('--esperado', $Esperado) }
if ($Pasta) { $argumentos += @('--pasta', $Pasta) }
& uv @argumentos
$codigo = $LASTEXITCODE
$Host.UI.RawUI.WindowTitle = if ($codigo -eq 0) { "TERMINOU - Agamemnon: lista $nome" } else { "PAROU COM ERRO - Agamemnon: lista $nome" }
exit $codigo
