"""Painel de acompanhamento na janela do terminal: pouca coisa, grande, legível de longe.

A arte é o Agamemnon de Duna (o general dos Titãs: um cérebro num cilindro de
preservação, montado num corpo de máquina) e, menor, o Omnius (a mente de rede, a esfera).
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from rich.align import Align
from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

CYMEK = r"""
        .-=========-.
       /  .-^^^^^-.  \
      |  / (@)(@)( \  |
      | |  )(@)(@)  | |
      |  \ (@)(@)( /  |
       \  '-.....-'  /
        '==[=====]=='
    ____.--[#####]--.____
   / o  ===[#####]===  o \
  /__.-'  /|  |  |\  '-.__\
 //      / |  |  | \      \\
//      /  |__|__|  \      \\
V      /_\         /_\      V
"""

ESFERA = r"""
   .-"-.
  / .o. \
  \ 'o' /
   '-.-'
"""

_FONTE = {
    "A": [" ### ", "#   #", "#####", "#   #", "#   #"],
    "G": [" ####", "#    ", "#  ##", "#   #", " ####"],
    "M": ["#   #", "## ##", "# # #", "#   #", "#   #"],
    "E": ["#####", "#    ", "#### ", "#    ", "#####"],
    "N": ["#   #", "##  #", "# # #", "#  ##", "#   #"],
    "O": [" ### ", "#   #", "#   #", "#   #", " ### "],
}


def letreiro(palavra: str) -> str:
    return "\n".join("  ".join(_FONTE[c][i] for c in palavra).replace("#", "█") for i in range(5))


def _duracao(segundos: float) -> str:
    segundos = max(0, int(segundos))
    return f"{segundos // 60} min {segundos % 60:02d} s" if segundos >= 60 else f"{segundos} s"


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


ETAPAS = ["Entrar no SEI", "Abrir a caixa", "Ler a lista de processos", "Conferir o total com o SEI",
          "Gravar o CSV"]


@dataclass
class Painel:
    """Estado da rodada; o `rich.live.Live` redesenha chamando `__rich__`."""
    caixa: str
    caixa_padrao: str
    destino: Path
    log: Path
    etapa: int = 0            # índice em ETAPAS da etapa em andamento
    pagina: int = 0
    paginas: int = 0
    lidos: int = 0
    total: int = 0
    erros: int = 0
    ultimos: deque = field(default_factory=lambda: deque(maxlen=5))
    inicio: float = field(default_factory=time.monotonic)
    inicio_lista: float | None = None
    fim: float | None = None
    resultado: str | None = None   # "ok" ou a mensagem de erro
    csv: Path | None = None

    def _cabecalho(self) -> Table:
        grade = Table.grid(padding=(0, 3))
        grade.add_column()
        grade.add_column(vertical="middle")
        direita = Group(
            Text(letreiro("AGAMEMNON"), style="bold dark_orange"),
            Text("General dos Titãs  ·  lê as caixas do SEI do ICMBio  ·  navegação pelo Omnius",
                 style="grey62"),
            Text(""),
            self._caixa(),
        )
        grade.add_row(Text(CYMEK.strip("\n"), style="dark_orange"), direita)
        return grade

    def _caixa(self) -> Panel:
        fora = self.caixa != self.caixa_padrao
        texto = Text(justify="center")
        texto.append("CAIXA EM USO\n", style="grey70")
        texto.append(self.caixa.upper(), style="black on bright_yellow" if fora else "black on bright_green")
        if fora:
            texto.append(f"\nfora da caixa padrão ({self.caixa_padrao}): escolhida de propósito", style="yellow")
        return Panel(texto, border_style="yellow" if fora else "green")

    def _progresso(self) -> Panel:
        largura = 60
        fracao = self.lidos / self.total if self.total else 0
        cheio = int(largura * fracao)
        barra = Text()
        barra.append("█" * cheio, style="bold green" if self.resultado == "ok" else "bold dark_orange")
        barra.append("░" * (largura - cheio), style="grey35")
        barra.append(f"  {100 * fracao:5.1f}%", style="bold white")
        numeros = Text(justify="center")
        numeros.append(_milhar(self.lidos), style="bold white")
        numeros.append(f"  de  {_milhar(self.total) if self.total else '?'}  processos", style="grey70")

        agora = self.fim or time.monotonic()
        decorrido = agora - self.inicio
        taxa = restam = None
        if self.inicio_lista is not None and self.lidos:
            taxa = self.lidos / max(agora - self.inicio_lista, 0.001)
            restam = (self.total - self.lidos) / taxa if taxa else None
        medidas = Table.grid(expand=True)
        for _ in range(5):
            medidas.add_column(justify="center")
        medidas.add_row(*(Text(t, style="grey58") for t in ("PÁGINA", "VELOCIDADE", "TEMPO", "FALTAM", "ERROS")))
        medidas.add_row(
            Text(f"{self.pagina} / {self.paginas}" if self.paginas else "-", style="bold"),
            Text(f"{taxa:.0f} proc/s" if taxa else "-", style="bold"),
            Text(_duracao(decorrido), style="bold"),
            Text("-" if restam is None or self.fim else _duracao(restam), style="bold"),
            Text(str(self.erros), style="bold red" if self.erros else "bold green"),
        )
        return Panel(Group(Align.center(numeros), Align.center(barra), medidas),
                     title="andamento", border_style="dark_orange")

    def _etapas(self) -> Panel:
        linhas = Text()
        for i, nome in enumerate(ETAPAS):
            if self.resultado not in (None, "ok") and i == self.etapa:
                linhas.append(f" X  {nome}\n", style="bold red")
            elif i < self.etapa or self.resultado == "ok":
                linhas.append(f" √  {nome}\n", style="green")
            elif i == self.etapa:
                linhas.append(f" ►  {nome}\n", style="bold yellow")
            else:
                linhas.append(f" ·  {nome}\n", style="grey50")
        return Panel(linhas, title="etapas", border_style="grey50")

    def _ultimos(self) -> Panel:
        linhas = Text()
        for i, numero in enumerate(reversed(self.ultimos)):
            linhas.append(f" {numero}\n", style="bold white" if i == 0 else "grey62")
        if not self.ultimos:
            linhas.append(" aguardando a primeira página...\n", style="grey50")
        return Panel(linhas, title="últimos lidos", border_style="grey50")

    def _rodape(self) -> Group:
        onde = Table.grid(padding=(0, 2))
        onde.add_column(style="grey58", justify="right")
        onde.add_column()
        onde.add_row("SALVANDO EM", str(self.csv or self.destino))
        onde.add_row("LOG", str(self.log))
        partes = [onde]
        if self.resultado == "ok":
            partes.append(Panel(Align.center(Text(
                f"CONCLUÍDO  ·  {_milhar(self.lidos)} processos  ·  confere com o total do SEI",
                style="black on bright_green")), border_style="green"))
        elif self.resultado:
            partes.append(Panel(Text(f"PAROU: {self.resultado}", style="bold red"), border_style="red"))
        else:
            partes.append(Text("  Só a lista da caixa é lida. Nenhum processo é aberto.", style="italic grey70"))
        return Group(*partes)

    def __rich__(self) -> Group:
        meio = Table.grid(expand=True, padding=(0, 1))
        meio.add_column(ratio=1)
        meio.add_column(ratio=1)
        meio.add_row(self._etapas(), self._ultimos())
        return Group(self._cabecalho(), self._progresso(), meio, self._rodape())


def abertura(console) -> None:
    """Tela de espera, antes de a sessão do SEI abrir (o login pode pedir digitação)."""
    grade = Table.grid(padding=(0, 3))
    grade.add_row(Text(CYMEK.strip("\n"), style="dark_orange"),
                  Group(Text(letreiro("AGAMEMNON"), style="bold dark_orange"), Text(""),
                        Text(ESFERA.strip("\n") + "   chamando o Omnius...", style="cyan")))
    console.print(grade)
    console.print()
