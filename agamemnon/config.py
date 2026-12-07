"""Configuração do Agamemnon, lida do `.env` na raiz do repositório (ver `.env.example`)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
AGENTE = RAIZ / "agente"

load_dotenv(RAIZ / ".env")


def _caminho(nome: str, padrao: str | Path) -> Path:
    return Path(os.getenv(nome) or padrao)


DESKTOP = Path.home() / "Desktop"
# Regra dura: a caixa (unidade do SEI) em que o Omnius navega para o Agamemnon. Outra
# caixa só por pedido explícito de quem roda, e sempre mostrada na tela.
CAIXA = os.getenv("AGAMEMNON_CAIXA") or "Auto de Infração"
# Todas as caixas com que quem usa trabalha (separadas por `;`), combinadas na instalação.
# Só informa: a navegação continua pela CAIXA, e outra caixa é sempre pedida por extenso.
CAIXAS_TRABALHO = [c.strip() for c in (os.getenv("AGAMEMNON_CAIXAS") or CAIXA).split(";") if c.strip()]
# Repositório do Omnius, que é quem navega no SEI. Padrão: a pasta ao lado deste repositório.
OMNIUS_DIR = _caminho("OMNIUS_DIR", RAIZ.parent / "omnius")
# Estado do loop e logs, fora do git.
ESTADO = _caminho("AGAMEMNON_ESTADO", RAIZ / "estado")
LOGS = _caminho("AGAMEMNON_LOGS", RAIZ / "logs")

# Pasta de salvamento: tudo o que é coletado do SEI (dado pessoal) fica nela, fora de
# qualquer repositório git. O programa a pede no começo (`escolher_dados`) e lembra a
# última resposta; AGAMEMNON_DADOS só muda a sugestão da primeira vez.
_LEMBRETE = ESTADO / "pasta-de-salvamento.txt"
DADOS_PADRAO = _caminho("AGAMEMNON_DADOS", Path.home() / "Desktop" / "Agamemnon-dados")


def dentro_de_git(pasta: Path) -> Path | None:
    """O repositório git que contém a pasta, se houver."""
    pasta = pasta.resolve()
    return next((p for p in (pasta, *pasta.parents) if (p / ".git").exists()), None)


def definir_dados(pasta: Path) -> None:
    """Aponta todos os caminhos de dados para a pasta de salvamento."""
    global DADOS, OMNIUS_DADOS, EXTRACAO, PACOTES, CAIXAS, VERIFICADO
    DADOS = Path(pasta)
    OMNIUS_DADOS = DADOS / "omnius"       # o que o Omnius baixa: banco, brutos, documentos
    EXTRACAO = DADOS / "agamemnon"        # o que o Agamemnon produz
    PACOTES = EXTRACAO / "pacotes"
    CAIXAS = EXTRACAO / "caixas"          # listas de processos por caixa
    VERIFICADO = EXTRACAO / "verificado"


def _lembrada() -> Path:
    if _LEMBRETE.exists():
        texto = _LEMBRETE.read_text(encoding="utf-8").strip()
        if texto:
            return Path(texto)
    return DADOS_PADRAO


def _problema(pasta: Path) -> str | None:
    """Por que a pasta não serve para salvar o que vem do SEI, ou None se serve."""
    if not pasta.is_absolute():
        return f"informe o caminho completo, e não '{pasta}'"
    repo = dentro_de_git(pasta)
    return f"{pasta} fica dentro do repositório git {repo}" if repo else None


def _seletor_ligado() -> bool:
    return os.getenv("AGAMEMNON_SELETOR", "1") != "0" and "PYTEST_CURRENT_TEST" not in os.environ


def _selecionar_pasta(inicial: Path) -> Path | None:
    """Janela do Windows para escolher a pasta de salvamento, aberta na última usada.
    Devolve None se a pessoa cancelar; levanta RuntimeError se não der para abrir a janela."""
    try:
        import tkinter
        from tkinter import filedialog, messagebox
        raiz = tkinter.Tk()
    except Exception as erro:  # sem tkinter ou sem tela
        raise RuntimeError(erro) from erro
    raiz.withdraw()
    raiz.attributes("-topmost", True)
    raiz.update()
    try:
        while True:
            escolha = filedialog.askdirectory(
                parent=raiz, mustexist=False,
                initialdir=str(inicial if inicial.exists() else Path.home()),
                title="Onde salvar o que vier do SEI? (fora de repositório git; tem dado pessoal)")
            if not escolha:
                return None
            pasta = Path(escolha)
            problema = _problema(pasta)
            if problema is None:
                return pasta
            messagebox.showerror("Pasta recusada", f"{problema}.\n\nEscolha outra pasta.", parent=raiz)
    finally:
        raiz.destroy()


def escolher_dados(pasta: str | Path | None = None, *, seletor: bool = False) -> Path:
    """Pergunta a pasta de salvamento a quem está rodando (Enter mantém a última) e a
    guarda para a próxima vez. Com `pasta` (a opção --pasta) ou sem terminal, não pergunta.
    Com `seletor` (rodadas que baixam do SEI), abre a janela do Windows de escolher pasta,
    na última usada; cancelar encerra sem baixar nada. AGAMEMNON_SELETOR=0 volta à pergunta
    no terminal. Pasta dentro de repositório git é recusada."""
    if pasta is None and seletor and _seletor_ligado():
        print("PASTA DE SALVAMENTO: escolha na janela que abriu (pode estar atrás desta).")
        try:
            selecionada = _selecionar_pasta(DADOS)
        except RuntimeError as erro:
            print(f"  Não consegui abrir a janela de escolher pasta ({erro}); pergunto aqui.")
        else:
            if selecionada is None:
                raise SystemExit("Escolha da pasta cancelada: nada foi baixado.")
            print(f"  {selecionada}\n")
            pasta = selecionada
    perguntar = pasta is None and sys.stdin.isatty()
    escolhida = Path(pasta) if pasta else DADOS
    while True:
        if perguntar:
            print("PASTA DE SALVAMENTO (fora do git; tem dado pessoal do SEI)")
            print(f"  Enter mantém: {escolhida}")
            resposta = input("  ou digite outro caminho: ").strip().strip('"')
            if resposta:
                escolhida = Path(resposta).expanduser()
        repo = dentro_de_git(escolhida) if escolhida.is_absolute() else None
        if not escolhida.is_absolute():
            problema = f"informe o caminho completo, e não '{escolhida}'"
        elif repo:
            problema = f"{escolhida} fica dentro do repositório git {repo}"
        else:
            break
        if not perguntar:
            raise SystemExit(f"pasta de salvamento recusada: {problema}")
        print(f"  RECUSADA: {problema}. Escolha outra.\n")
        escolhida = _lembrada() if dentro_de_git(_lembrada()) is None else DADOS_PADRAO
    escolhida.mkdir(parents=True, exist_ok=True)
    ESTADO.mkdir(parents=True, exist_ok=True)
    _LEMBRETE.write_text(str(escolhida), encoding="utf-8")
    definir_dados(escolhida)
    return escolhida


definir_dados(_lembrada())


def claude_exe() -> str:
    """claude.exe: CLAUDE_EXE ou o mais recente instalado pelo app desktop."""
    if os.getenv("CLAUDE_EXE"):
        return os.environ["CLAUDE_EXE"]
    bases = [Path(os.environ.get("APPDATA", "")) / "Claude/claude-code",
             *Path(os.environ.get("LOCALAPPDATA", "")).glob("Packages/Claude_*/LocalCache/Roaming/Claude/claude-code")]
    achados = [p for base in bases for p in Path(base).glob("*/*/claude.exe")]
    return str(max(achados, key=lambda p: p.stat().st_mtime)) if achados else "claude"


if __name__ == "__main__":
    for nome in ("RAIZ", "OMNIUS_DIR", "DADOS", "OMNIUS_DADOS", "EXTRACAO", "ESTADO", "LOGS"):
        valor = globals()[nome]
        print(f"{nome:13} {valor}  {'ok' if valor.exists() else '(não existe)'}")
    print(f"{'CAIXA':13} {CAIXA}")
    print(f"{'CAIXAS':13} {'; '.join(CAIXAS_TRABALHO)}")
    print(f"{'CLAUDE_EXE':13} {claude_exe()}")
