"""Abertura da janela de comando: o Agamemnon de Duna e o letreiro.

A arte é o general dos Titãs (um cérebro num cilindro de preservação, montado num corpo de
máquina) e, menor, o Omnius (a mente de rede, a esfera). Depois da abertura a janela mostra
só linhas simples; o acompanhamento visual é o painel web (Corrin), que lê o diário.
"""
from __future__ import annotations

from rich.console import Console, Group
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


def abertura(console: Console) -> None:
    grade = Table.grid(padding=(0, 3))
    grade.add_row(Text(CYMEK.strip("\n"), style="dark_orange"),
                  Group(Text(letreiro("AGAMEMNON"), style="bold dark_orange"), Text(""),
                        Text("General dos Titãs · lê as caixas do SEI do ICMBio", style="grey70"),
                        Text(""),
                        Text(ESFERA.strip("\n") + "   navegação no SEI pelo Omnius", style="cyan")))
    console.print(grade)
    console.print()
