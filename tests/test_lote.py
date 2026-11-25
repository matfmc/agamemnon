"""Pacotes e lote do modelo, sem rede. Dados fictícios."""
from agamemnon import lote, pacotes


def _proc(tmp_path):
    docs = tmp_path / "omnius" / "documentos" / "99999000001202600"
    docs.mkdir(parents=True)
    (docs / "1.txt").write_text("AUTO DE INFRAÇÃO nº 123456-B lavrado em 10/01/2020 contra Fulano.", encoding="utf-8")
    (docs / "2.txt").write_text("x" * 5000 + " foi reconhecida a prescrição intercorrente " + "y" * 5000, encoding="utf-8")
    (docs / "3.txt").write_text("texto secreto que não devia aparecer", encoding="utf-8")
    (docs / "4.txt").write_text("Despacho final: arquive-se.", encoding="utf-8")
    velho = r"C:\Users\Fulano\Desktop\Agamemnon-dados\omnius\documentos\99999000001202600"
    d = lambda o, sei, tit, sit="baixado", tipo="DOCUMENTO": {
        "ordem": str(o), "sei": sei, "tipo": tipo, "titulo": tit, "data": "2020-01-10", "unidade": "UC-X",
        "situacao": sit, "inacessivel_por": "", "texto": f"{velho}\\{o}.txt"}
    return {"processo": "99999.000001/2026-00", "processo_numeros": "99999000001202600", "tipo_processo": "Auto de Infração",
            "documentos": [d(1, "1000001", "Auto de Infração 123456-B"), d(2, "1000002", "Memorando 5"),
                           d(3, "1000003", "Parecer 9", sit="NÃO OBTEVE ACESSO"), d(4, "1000004", "Despacho 7")],
            "andamentos": [{"data_hora": "2020-01-10 10:00", "unidade": "UC-X", "descricao": "Processo recebido"}]}, \
        tmp_path / "omnius" / "documentos"


def test_pacote_inteiro_trechos_e_sem_inacessivel(tmp_path):
    proc, docs = _proc(tmp_path)
    texto, res = pacotes.montar(proc, docs)
    assert "AUTO DE INFRAÇÃO nº 123456-B" in texto and "· INTEIRO" in texto
    assert "SÓ TRECHOS" in texto and "prescrição intercorrente" in texto and "x" * 2000 not in texto
    assert "texto secreto" not in texto and "Parecer 9" not in texto     # sem acesso não entra
    assert "arquive-se" in texto                                         # último documento vai inteiro
    assert res["fora"] == 1 and res["inteiros"] == 2 and res["em_trechos"] == 1
    inverso, _ = pacotes.montar(proc, docs, "inversa")
    assert inverso.index("arquive-se") < inverso.index("123456-B lavrado")


def test_valores_e_concordancia():
    assert lote.concordam("03", "sim", "Sim, termo 123") is True
    assert lote.concordam("03", "não", "sim") is False
    assert lote.concordam("02", "123456-B", "0123456-b") is True
    assert lote.concordam("02", "123456-B | 777-A", "777-A | 123456-B") is True
    assert lote.concordam("13", "2021-03-05", "05/03/2021") is True
    assert lote.concordam("11", "HOMOLOGADO MAJORADO", "HOMOLOGADO") is True
    assert lote.concordam("11", "SEM JULGAMENTO", "sem julgamento registrado") is True
    assert lote.concordam("21", "sim", "indício: andamento na PFE") is None
    assert lote.concordam("09", "um resumo", "outro") is None


def test_evidencia_confere(tmp_path):
    proc, docs = _proc(tmp_path)
    texto, _ = pacotes.montar(proc, docs)
    tn = lote.normal(texto)
    r = {"valor": "123456-B", "sei": ["1000001"], "evidencia": "AUTO DE INFRAÇÃO   nº 123456-B", "confianca": "alta"}
    assert lote.confere(r, tn, {"1000001"})
    assert not lote.confere({**r, "evidencia": "auto nº 999"}, tn, {"1000001"})
    assert not lote.confere({**r, "sei": ["5555555"]}, tn, {"1000001"})
    assert lote.confere({**r, "valor": "", "evidencia": ""}, tn, set())


def _r(valor, conf="alta"):
    return {"valor": valor, "detalhe": "", "sei": [], "evidencia": "", "confianca": conf, "obs": ""}


def test_revisao_reforcada_quando_diverge_do_gaijul():
    a = {f"p{n}": _r("") for n in lote.NUMS} | {"p03": _r("não"), "p02": _r("123456-B")}
    b = {f"p{n}": _r("") for n in lote.NUMS} | {"p03": _r("não"), "p02": _r("123456-B")}
    resp = {"p03_embargo": "sim", "p03_fonte": "gaijul", "p02_numero_ai": "123456-B", "p02_fonte": "gaijul"}
    itens = lote.itens_de_revisao(a, b, resp, {}, {})
    p03 = next(i for i in itens if i["pergunta"] == "p03")
    assert p03["reforcada"] and "GAIJUL" in p03["motivo"] and p03["referencia"]["fonte"] == "GAIJUL"
    assert not any(i["pergunta"] == "p02" for i in itens)       # concorda com o GAIJUL: não revisa


def test_revisao_quando_leituras_discordam_e_consolidacao():
    a = {f"p{n}": _r("") for n in lote.NUMS} | {"p17": _r("sim")}
    b = {f"p{n}": _r("") for n in lote.NUMS} | {"p17": _r("não")}
    itens = lote.itens_de_revisao(a, b, {}, {}, {})
    assert [i["pergunta"] for i in itens] == ["p17"] and not itens[0]["reforcada"]
    rev = {"itens": [{"pergunta": "p17", "valor": "sim", "detalhe": "", "sei": ["1000002"], "evidencia": "Relatório",
                      "confianca": "alta", "decisao": "leitura_a", "motivo": "há o relatório"}]}
    linha = lote.consolidar({"processo": "99999.000001/2026-00", "processo_numeros": "99999000001202600"},
                            a, b, rev, itens, {}, "piloto")
    assert linha["p17_valor"] == "sim" and linha["p17_fonte"] == "revisão (Opus)" and linha["p17_revisao"] == "leitura_a"
    assert set(lote.COLUNAS) == set(linha)


def test_piloto_metade_com_divergencia():
    tabela = [{"processo_numeros": f"9999900000{i:02d}202600"} for i in range(30)]
    resp = {p["processo_numeros"]: {"p03_diverge": "sim" if i < 8 else ""} for i, p in enumerate(tabela)}
    escolhidos = lote.escolher(tabela, resp, 10)
    assert len(escolhidos) == 10
    assert sum(resp[p["processo_numeros"]]["p03_diverge"] == "sim" for p in escolhidos) == 5
    assert escolhidos == lote.escolher(tabela, resp, 10)          # estável


def test_por_pergunta_preenche_o_que_faltou():
    d = lote.por_pergunta({"respostas": [{"pergunta": "p03", **_r("sim")}]})
    assert list(d) == [f"p{n}" for n in lote.NUMS] and d["p03"]["valor"] == "sim"
    assert d["p01"]["confianca"] == "sem_evidencia" and lote.por_pergunta(None) is None
