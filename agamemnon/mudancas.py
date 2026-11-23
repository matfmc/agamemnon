"""O que mudou num processo entre duas coletas.

A comparação é feita na hora de exportar: antes de regravar o CSV de um processo, lê-se o que
estava gravado e compara-se com o que acabou de vir do SEI. Só enxerga mudanças entre duas
coletas; o que aconteceu antes da primeira já está no histórico do próprio processo.

O relatório sai em `<pasta>/agamemnon/caixas/<origem>/mudancas-<o quê>-<data-hora>.csv`, uma
linha por mudança, e só é gravado quando há alguma.
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

COLUNAS = ["processo", "processo_numeros", "mudanca", "identificador", "descricao", "antes", "agora",
           "coleta_anterior", "coleta_atual"]


def ler_csv(arquivo: Path) -> list[dict] | None:
    """As linhas de um CSV já exportado, ou None se ele ainda não existe (processo novo para nós)."""
    if not arquivo.exists():
        return None
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


class Mudancas:
    def __init__(self) -> None:
        self.linhas: list[dict] = []
        self.processos: set[str] = set()
        self.contagem: dict[str, int] = {}

    def anotar(self, processo: str, numero: str, mudanca: str, identificador: str = "", descricao: str = "",
               antes: str = "", agora: str = "", coleta_anterior: str = "", coleta_atual: str = "") -> None:
        self.linhas.append({"processo": processo, "processo_numeros": numero, "mudanca": mudanca,
                            "identificador": identificador, "descricao": descricao, "antes": antes, "agora": agora,
                            "coleta_anterior": coleta_anterior, "coleta_atual": coleta_atual})
        self.processos.add(numero)
        self.contagem[mudanca] = self.contagem.get(mudanca, 0) + 1

    def documentos(self, arv: dict, antes: list[dict] | None, agora: list[dict]) -> None:
        """Compara a árvore nova com o `documentos.csv` anterior do processo, pelo id do documento."""
        processo, numero, atual = arv["protocolo"], arv["numero"], arv.get("coletado_em") or ""
        if antes is None:
            self.anotar(processo, numero, "processo novo", descricao=f"{len(agora)} documentos", coleta_atual=atual)
            return
        anterior = next((l.get("coletado_em") or "" for l in antes), "")
        velhos, novos = {l["id"]: l for l in antes}, {str(l["id"]): l for l in agora}
        for i, l in novos.items():
            if i not in velhos:
                self.anotar(processo, numero, "documento novo", i, l["titulo"], agora=l["acesso"],
                            coleta_anterior=anterior, coleta_atual=atual)
                continue
            v = velhos[i]
            for campo in ("titulo", "formato", "acesso"):
                # `acesso` não existia nas primeiras exportações: sem valor antigo, não há o que comparar.
                if v.get(campo) not in (None, "", str(l[campo])):
                    self.anotar(processo, numero, f"documento mudou ({campo})", i, l["titulo"], v[campo], str(l[campo]),
                                anterior, atual)
        for i, v in velhos.items():
            if i not in novos:
                self.anotar(processo, numero, "documento saiu da árvore", i, v.get("titulo", ""),
                            coleta_anterior=anterior, coleta_atual=atual)

    def andamentos(self, processo: str, numero: str, antes: list[dict] | None, agora: list[dict], atual: str) -> None:
        """Compara o histórico novo com o `historico.csv` anterior. Os andamentos só se acumulam,
        então os novos são os que passam da quantidade anterior."""
        if antes is None:
            self.anotar(processo, numero, "processo novo", descricao=f"{len(agora)} andamentos", coleta_atual=atual)
            return
        anterior = next((l.get("coletado_em") or "" for l in antes), "")
        if len(agora) < len(antes):
            self.anotar(processo, numero, "histórico encolheu", antes=str(len(antes)), agora=str(len(agora)),
                        coleta_anterior=anterior, coleta_atual=atual)
        for l in agora[len(antes):]:
            self.anotar(processo, numero, "andamento novo", l["data_hora"],
                        f"{l['unidade']} · {l['usuario_nome']} · {l['descricao']}", coleta_anterior=anterior,
                        coleta_atual=atual)

    def resumo(self) -> str:
        if not self.linhas:
            return "nada mudou desde a coleta anterior"
        partes = ", ".join(f"{n} × {m}" for m, n in sorted(self.contagem.items(), key=lambda par: -par[1]))
        n = len(self.processos)
        return f"{n} processo{'s' if n != 1 else ''} mud{'aram' if n != 1 else 'ou'}: {partes}"

    def gravar(self, pasta: Path, o_que: str) -> Path | None:
        if not self.linhas:
            return None
        arq = pasta / f"mudancas-{o_que}-{datetime.now():%Y-%m-%d-%H%M}.csv"
        pasta.mkdir(parents=True, exist_ok=True)
        with arq.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";", quoting=csv.QUOTE_ALL)
            w.writeheader()
            w.writerows(self.linhas)
        return arq
