"""Página local para ver a tabela de processos: a lista em cima e, ao clicar, o processo.

    uv run python -m agamemnon.visualizador "EI CT Itaituba"
    uv run python -m agamemnon.visualizador "EI CT Itaituba" --abrir    gera e abre no navegador

Não vai ao SEI. Lê a `tabela-processos-*.csv` mais recente da caixa (rode antes
`agamemnon.tabela`) e grava em `<pasta>/agamemnon/caixas/<caixa>/visualizador/`:

    index.html        a página (cópia de `agamemnon/visualizador.html`, sem dado nenhum)
    processos.js      as colunas simples de todos os processos
    p/<processo>.js   documentos, andamentos e contagens de um processo, lidos ao clicar

Se a caixa tiver um `respostas-*.csv` (de `agamemnon.respostas`), o mais recente entra junto:
cada pergunta já respondida vira uma coluna da lista, logo depois do processo, e o processo
ganha a aba "Respostas".

Se houver respostas do modelo (`modelo/<rodada>/modelo-respostas-*.csv`, de `agamemnon.lote`), a
mais recente entra por cima: rodadas `caixa-*` antes de `piloto-*`, entre iguais a de arquivo mais
novo. Na lista, o processo que o modelo já leu mostra o valor do modelo, marcado onde ele discorda
da referência ou corrige o GAIJUL; o que ainda não foi lido mostra o valor sem modelo. Na aba
Respostas vêm valor, evidência, referência e revisão do modelo, e embaixo a resposta sem modelo.

A revisão humana (conferido, observação e valor corrigido, por processo e por pergunta) é
feita na própria página e gravada por ela em `<caixa>/revisao/` (`revisao.json`, a fonte, e
`revisao.csv`, para o Excel), fora do visualizador e dos CSVs de resposta. Ao gerar, a página
lê o `revisao.json` e já abre com o que foi revisado.

Abre com dois cliques no `index.html`, sem servidor: por isso os dados vão em `.js`, que a
página carrega do disco (um `fetch` de arquivo local o navegador recusa). É só leitura. Tem os
mesmos dados pessoais da tabela e fica só na pasta de salvamento.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from . import config, respostas
from .caixa import _milhar, _pasta
from .config import LOGS
from .diario import Diario
from .tabela import EM_JSON, _mais_recente

ETAPAS = ["Ler a tabela de processos", "Gravar um arquivo por processo", "Gravar a página"]
PAGINA = Path(__file__).with_name("visualizador.html")
# Título curto de cada pergunta na lista de processos. Só entra na lista a pergunta que já tem
# resposta em algum processo: as pendentes de modelo ficam na aba Respostas até serem respondidas.
NA_LISTA = {"01": "É auto?", "02": "Nº do AI", "03": "Embargo", "04": "Apreensão", "05": "Tipo do último doc.",
            "06": "Unidade do último doc.", "07": "Data do último doc.", "08": "Assunto do último doc.",
            "09": "Resumo do último doc.", "10": "Prescrição", "11": "Julgamento 1ª", "12": "Julgamento 2ª",
            "13": "Data da decisão", "14": "Conversão de multa", "15": "PRAD", "16": "Indícios de ciência",
            "17": "Rel. circunst.", "18": "Indícios aleg. finais", "19": "Parado > 3 anos", "20": "Lavratura",
            "21": "PFE"}


# Campos de cada pergunta no `modelo-respostas-*.csv` (prefixados por `pNN_`).
CAMPOS_MODELO = ["valor", "detalhe", "fonte", "confianca", "sei", "evidencia", "referencia", "referencia_fonte",
                 "concorda_referencia", "revisao", "motivo"]


def colunas_da_lista(resp: dict[str, dict], modelo: dict[str, dict] | None = None) -> list[dict]:
    """Uma coluna por pergunta respondida (sem modelo ou pelo modelo), na ordem do formulário: a
    chave do valor principal, o título curto e as colunas que dizem se GAIJUL e SEI divergem."""
    modelo = modelo or {}
    return [{"k": principal, "n": n, "t": NA_LISTA.get(n, texto), "texto": texto,
             "diverge": [c for c in cols if c.endswith("_diverge")]}
            for n, texto, principal, cols in respostas.PERGUNTAS
            if any(l.get(principal) for l in resp.values()) or any(m.get(f"p{n}_valor") for m in modelo.values())]


# Quanto vale cada nível de confiança na nota do processo (0 a 100). A resposta que discorda da
# referência vale metade: pode estar certa (o GAIJUL erra), mas pede um olho humano.
NIVEIS = ["ok", "media", "baixa", "grave"]
PESO = {"ok": 1.0, "media": 0.6, "baixa": 0.25, "grave": 0.0}


def nivel(m: dict, p: str) -> str:
    """O nível de confiança de uma resposta do modelo: `grave` se a revisão ficou indeterminada,
    `baixa` para confiança baixa ou sem evidência, `media` para média e `ok` para alta."""
    if m.get(p + "revisao") == "indeterminado":
        return "grave"
    return {"alta": "ok", "media": "media"}.get(m.get(p + "confianca", ""), "baixa")


def origem(fonte: str) -> str:
    """De onde veio a resposta do modelo: consenso das leituras A e B, revisão (Sonnet ou Opus)
    ou uma leitura só."""
    if fonte.startswith("leituras A e B"):
        return "ab"
    if "Opus" in fonte:
        return "opus"
    if "Sonnet" in fonte:
        return "sonnet"
    return "uma"


def _resumo_modelo(m: dict) -> dict:
    """Os sinais do processo inteiro, sobre todas as perguntas que o modelo respondeu: a nota de
    confiabilidade, quantas há em cada nível e as contagens que os filtros usam."""
    respondidas = [f"p{n}_" for n, *_ in respostas.PERGUNTAS if m.get(f"p{n}_valor") or m.get(f"p{n}_confianca")]
    conta = dict.fromkeys(NIVEIS, 0)
    pontos = 0.0
    saida = {"modelo": 1, "modelo_nc": 0, "modelo_cg": 0, "m_rev": 0, "m_ind": 0, "m_baixa": 0, "m_nc_gaijul": 0,
             "m_nc_cruz": 0}
    for p in respondidas:
        nv = nivel(m, p)
        conta[nv] += 1
        nc = m.get(p + "concorda_referencia") == "não"
        pontos += PESO[nv] * (0.5 if nc else 1)
        saida["modelo_nc"] += nc
        saida["m_nc_gaijul"] += nc and m.get(p + "referencia_fonte") == "GAIJUL"
        saida["m_nc_cruz"] += nc and m.get(p + "referencia_fonte") == "cruzamento"
        saida["modelo_cg"] += m.get(p + "revisao") == "corrige_gaijul"
        saida["m_rev"] += origem(m.get(p + "fonte", "")) in ("sonnet", "opus")
        saida["m_ind"] += nv == "grave"
        saida["m_baixa"] += nv in ("baixa", "grave")
    saida["conf"] = round(100 * pontos / len(respondidas)) if respondidas else ""
    saida["conf_n"] = [conta[n] for n in NIVEIS]
    # alertas do processo, da coluna `alertas` do lote: sem auto lavrado, fora do GAIJUL, "não" por ausência
    al = m.get("alertas", "")
    saida["alertas"] = al
    saida["m_sa"] = int("sem auto lavrado" in al)
    saida["m_fg"] = int("fora do GAIJUL" in al)
    saida["m_aus"] = int("por ausência" in al)
    return saida


def _na_lista(colunas: list[dict], r: dict, m: dict | None = None) -> dict:
    """Os valores de um processo para a lista. Sem modelo, `<chave>_dv` marca a divergência entre
    GAIJUL e SEI e `<chave>_f` diz de onde veio o valor. Com modelo, vale o valor do modelo;
    `<chave>_nc` marca onde ele não concorda com a referência, `<chave>_cg` onde a revisão corrigiu
    o GAIJUL, `<chave>_nv` o nível de confiança, `<chave>_o` a origem e `<chave>_se` a falta de
    evidência; o processo ganha os sinais de `_resumo_modelo`."""
    saida = _resumo_modelo(m) if m else {}
    for c in colunas:
        if m:
            p = f"p{c['n']}_"
            k = c["k"]
            saida[k] = m.get(p + "valor", "")
            if not (saida[k] or m.get(p + "confianca")):
                continue
            saida[k + "_nv"] = nivel(m, p)
            saida[k + "_o"] = origem(m.get(p + "fonte", ""))
            if m.get(p + "concorda_referencia") == "não":
                saida[k + "_nc"] = 1
            if m.get(p + "revisao") == "corrige_gaijul":
                saida[k + "_cg"] = 1
            if not m.get(p + "evidencia"):
                saida[k + "_se"] = 1
            continue
        saida[c["k"]] = r.get(c["k"], "")
        if r.get(f"p{c['n']}_fonte"):
            saida[c["k"] + "_f"] = r[f"p{c['n']}_fonte"]
        if any(r.get(d) == "sim" for d in c["diverge"]):
            saida[c["k"] + "_dv"] = 1
    return saida


def _do_modelo(m: dict) -> dict:
    """As respostas do modelo de um processo, por pergunta, só com as que têm algo."""
    saida = {}
    for n, *_ in respostas.PERGUNTAS:
        campos = {c: m.get(f"p{n}_{c}", "") for c in CAMPOS_MODELO}
        if any(campos.values()):
            saida[n] = campos
    return saida


def relocar(caminho: str, documentos: Path | None) -> str:
    """O catálogo grava o caminho absoluto do arquivo na máquina da coleta. Se a pasta de
    salvamento mudou de lugar (outra máquina, outro disco), o link da página apontaria para o
    lugar antigo: troca tudo até `omnius\\documentos\\` pela pasta de documentos atual."""
    if not caminho or documentos is None:
        return caminho
    marca = "omnius/documentos/"
    pos = caminho.replace("\\", "/").lower().rfind(marca)
    if pos < 0:
        return caminho
    resto = caminho[pos + len(marca):].replace("\\", "/")
    return str(documentos.joinpath(*resto.split("/")))


def _relocar_docs(l: dict, documentos: Path | None) -> dict:
    if documentos is None or not isinstance(l.get("documentos"), list):
        return l
    docs = [{**d, **{c: relocar(d[c], documentos) for c in ("arquivo", "texto") if isinstance(d.get(c), str)}}
            for d in l["documentos"]]
    return {**l, "documentos": docs}


def _js(chamada: str, dados, fecho: str) -> str:
    return chamada + json.dumps(dados, ensure_ascii=False, separators=(",", ":")) + fecho + "\n"


def gerar(linhas: list[dict], destino: Path, origem: str, tabela: str, ao_gravar=None,
          resp: dict[str, dict] | None = None, arquivo_respostas: str = "",
          documentos: Path | None = None, modelo: dict[str, dict] | None = None,
          arquivo_modelo: str = "", revisao: dict | None = None, pasta_revisao: str = "") -> Path:
    """Grava a página e os dados em `destino`. `linhas` são as da tabela, com o JSON já lido;
    `resp`, se houver, são as linhas do `respostas-*.csv` por processo (só dígitos);
    `modelo`, se houver, as do `modelo-respostas-*.csv`, também por processo;
    `documentos`, se houver, é a pasta atual dos documentos baixados (ver `relocar`);
    `revisao`, se houver, é o `revisao.json` da caixa, que a página junta com o que tiver no navegador."""
    resp = resp or {}
    modelo = modelo or {}
    linhas = [_relocar_docs(l, documentos) for l in linhas]
    por_processo = destino / "p"
    por_processo.mkdir(parents=True, exist_ok=True)
    nomes = set()
    for i, l in enumerate(linhas, 1):
        nome = f"{l['processo_numeros']}.js"
        nomes.add(nome)
        dados = dict(l)
        if l["processo_numeros"] in resp:
            dados["respostas"] = resp[l["processo_numeros"]]
        if l["processo_numeros"] in modelo:
            dados["modelo"] = _do_modelo(modelo[l["processo_numeros"]])
        (por_processo / nome).write_text(_js("AGAMEMNON_PROCESSO(", dados, ");"), encoding="utf-8")
        if ao_gravar:
            ao_gravar(i, l)
    for velho in por_processo.glob("*.js"):   # processo que saiu da caixa não fica para trás
        if velho.name not in nomes:
            velho.unlink()
    colunas = colunas_da_lista(resp, modelo)
    resumo = {"caixa": origem, "gerado_em": f"{datetime.now():%Y-%m-%d %H:%M}", "tabela": tabela,
              "respostas": arquivo_respostas if resp else "",
              "modelo": arquivo_modelo if modelo else "",
              "revisao": revisao or {}, "pasta_revisao": pasta_revisao,
              "colunas_respostas": [{"k": c["k"], "n": c["n"], "t": c["t"], "texto": c["texto"]} for c in colunas],
              "perguntas": [{"n": n, "texto": t, "k": k, "colunas": cols} for n, t, k, cols in respostas.PERGUNTAS]
              if resp or modelo else [],
              "processos": [{**{k: v for k, v in l.items() if k not in EM_JSON},
                             **_na_lista(colunas, resp.get(l["processo_numeros"], {}), modelo.get(l["processo_numeros"]))}
                            for l in linhas]}
    (destino / "processos.js").write_text(_js("window.AGAMEMNON=", resumo, ";"), encoding="utf-8")
    shutil.copyfile(PAGINA, destino / "index.html")
    return destino / "index.html"


def ler_tabela(arquivo: Path) -> list[dict]:
    csv.field_size_limit(10 ** 9)
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        return [{**l, **{c: json.loads(l[c]) for c in EM_JSON}} for l in csv.DictReader(f, delimiter=";")]


def ler_respostas(arquivo: Path) -> dict[str, dict]:
    """As linhas do `respostas-*.csv` por processo (só dígitos)."""
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        return {l["processo_numeros"]: l for l in csv.DictReader(f, delimiter=";")}


def achar_modelo(da_caixa: Path) -> Path | None:
    """O `modelo-respostas-*.csv` a usar: rodadas da caixa inteira (`caixa-*`) antes dos pilotos;
    entre iguais, o de arquivo mais novo (a rodada em andamento o regrava a cada bloco)."""
    return max(da_caixa.glob("modelo/*/modelo-respostas-*.csv"),
               key=lambda a: (a.parent.name.startswith("caixa-"), a.stat().st_mtime), default=None)


def ler_modelo(arquivo: Path) -> dict[str, dict]:
    """As linhas do `modelo-respostas-*.csv` por processo (só dígitos). Processo que o modelo
    ainda não leu não está no arquivo."""
    csv.field_size_limit(10 ** 9)
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        return {l["processo_numeros"]: l for l in csv.DictReader(f, delimiter=";")}


PASTA_REVISAO = "revisao"


def ler_revisao(arquivo: Path) -> dict:
    """O `revisao.json` que a página grava. Se ainda não existe, nada foi revisado. Se não abre,
    para: gerar a página sem ele faria a página gravar por cima e perder a revisão."""
    if not arquivo.exists():
        return {}
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{arquivo} não é um JSON válido ({e}); conserte ou mova o arquivo antes de gerar a página")
    if not isinstance(dados, dict) or not isinstance(dados.get("processos", {}), dict):
        raise SystemExit(f"{arquivo} não tem o formato da revisão (um objeto com 'processos')")
    return dados


def rodar(origem: str, pasta: str | None = None, abrir: bool = False) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    destino = da_caixa / "visualizador"
    diario = Diario("agamemnon", LOGS, tarefa=f"Visualizador dos processos da caixa {origem} (sem ir ao SEI)",
                    unidade="processos", etapas=ETAPAS, destino=str(destino))
    try:
        arq = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos (rode antes agamemnon.tabela)")
        diario.inicio(f"lendo {arq.name}", etapa=0)
        linhas = ler_tabela(arq)
        arq_resp = max(da_caixa.glob("respostas-*.csv"), default=None)
        resp = ler_respostas(arq_resp) if arq_resp else {}
        if arq_resp:
            velha = arq_resp.stat().st_mtime < arq.stat().st_mtime
            diario.diga(f"respostas: {arq_resp.name}" + (" (mais velhas que a tabela: rode de novo agamemnon.respostas)"
                                                         if velha else ""), nivel="aviso" if velha else "info", etapa=0)
        else:
            diario.diga("sem respostas-*.csv na caixa: a página sai sem as respostas sem modelo", nivel="aviso", etapa=0)
        arq_modelo = achar_modelo(da_caixa)
        modelo = ler_modelo(arq_modelo) if arq_modelo else {}
        if arq_modelo:
            diario.diga(f"respostas do modelo: {arq_modelo.parent.name}/{arq_modelo.name} "
                        f"({_milhar(len(modelo))} de {_milhar(len(linhas))} processos lidos)", etapa=0)
        else:
            diario.diga("sem modelo-respostas-*.csv na caixa: a página sai sem as respostas do modelo", etapa=0)
        pasta_rev = da_caixa / PASTA_REVISAO
        pasta_rev.mkdir(exist_ok=True)
        revisao = ler_revisao(pasta_rev / "revisao.json")
        diario.diga(f"revisão: {_milhar(len(revisao.get('processos', {})))} processos revisados em {pasta_rev}"
                    if revisao else f"revisão: nada ainda; a página grava em {pasta_rev}", etapa=0)
        pagina = gerar(linhas, destino, origem, arq.name, lambda i, l: diario.andamento(
            f"gravando {l['processo']}", etapa=1, feitos=i, total=len(linhas), sem_linha=bool(i % 200 and i != len(linhas))),
            resp, arq_resp.name if arq_resp else "", config.OMNIUS_DADOS / "documentos",
            modelo, f"{arq_modelo.parent.name}/{arq_modelo.name}" if arq_modelo else "", revisao, str(pasta_rev))
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    diario.fim(f"CONCLUÍDO: {_milhar(len(linhas))} processos; abra {pagina}", etapa=2, feitos=len(linhas), total=len(linhas))
    if abrir:
        webbrowser.open(pagina.as_uri())
    return 0


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    abrir = "--abrir" in args
    args = [a for a in args if a != "--abrir"]
    pasta = None
    if "--pasta" in args:
        i = args.index("--pasta")
        pasta, args = args[i + 1], args[:i] + args[i + 2:]
    return rodar(args[0], pasta, abrir)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
