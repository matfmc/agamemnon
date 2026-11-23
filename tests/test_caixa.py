"""Lista de uma caixa, sem rede: eventos do Omnius -> diário -> CSV. Dados fictícios."""
import csv
import json

from agamemnon.caixa import acompanhar, concluir
from agamemnon.diario import Diario


def numero(i: int) -> str:
    return f"99999.{i:06d}/2026-00"


def eventos_do_omnius(tmp_path, n: int, confere: bool = True) -> list[str]:
    lista = tmp_path / "lista.json"
    lista.write_text(json.dumps({"processos": [{"id": str(i), "numero": numero(i)} for i in range(n)]}),
                     encoding="utf-8")
    return [json.dumps(e) for e in (
        {"evento": "login", "url": "https://sei.exemplo", "unidade": "Caixa Fictícia"},
        {"evento": "sessao_ok", "unidade": "Caixa Fictícia"},
        {"evento": "pagina", "pagina": 1, "paginas": 1, "na_pagina": n, "lidos": n, "total": n, "ms": 5, "novos": []},
        {"evento": "fim", "lidos": n, "total": n if confere else n + 1, "confere": confere, "lista": str(lista),
         "bruto": "x"},
    )]


def diario_e_eventos(tmp_path):
    d = Diario("agamemnon", tmp_path / "logs", eco=False, tarefa="Lista da caixa Caixa Fictícia")
    ler = lambda: [json.loads(l) for arq in (tmp_path / "logs").glob("eventos-*.jsonl")
                   for l in arq.read_text(encoding="utf-8").splitlines()]
    return d, ler


def test_lista_vira_csv_de_texto_e_conta_o_que_mudou(tmp_path):
    d, ler = diario_e_eventos(tmp_path)
    destino = tmp_path / "caixas"
    destino.mkdir()
    (destino / "processos-2026-01-01.csv").write_text(
        '"processo";"processo_numeros"\n"99999.000000/2026-00";"99999000000202600"\n"99999.000099/2026-00";"x"\n',
        encoding="utf-8-sig")
    arq = destino / "processos-2026-11-23.csv"

    fim = acompanhar(["lixo que não é json\n"] + eventos_do_omnius(tmp_path, 3), d)
    assert concluir(fim, 0, d, arq) == 0

    assert arq.read_text(encoding="utf-8-sig").splitlines()[:2] == [
        '"processo";"processo_numeros";"coletado_em"', '"99999.000000/2026-00";"99999000000202600";""']
    assert len(list(csv.reader(arq.open(encoding="utf-8-sig"), delimiter=";"))) == 4
    evs = ler()
    assert evs[-1]["estado"] == "fim" and evs[-1]["nivel"] == "ok" and evs[-1]["feitos"] == 3
    assert evs[-1]["contadores"] == {"entraram": 2, "saíram": 1}
    assert [e.get("etapa") for e in evs if "etapa" in e] == [0, 1, 2, 3, 4, 4]
    assert any(e["nivel"] == "aviso" and "lixo" in e["texto"] for e in evs)


def test_nada_e_gravado_quando_nao_confere_ou_o_omnius_cai(tmp_path):
    d, ler = diario_e_eventos(tmp_path)
    arq = tmp_path / "caixas" / "processos.csv"
    fim = acompanhar(eventos_do_omnius(tmp_path, 3, confere=False), d)
    assert concluir(fim, 2, d, arq) == 1
    assert concluir(acompanhar(eventos_do_omnius(tmp_path, 3), d), 0, d, arq, esperado=5) == 1
    assert concluir(acompanhar(eventos_do_omnius(tmp_path, 3)[:2], d), 1, d, arq) == 1
    assert not arq.exists()
    assert [e["estado"] for e in ler() if "estado" in e] == ["falhou"] * 3
