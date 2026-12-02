"""Pacotes e lote do modelo, sem rede. Dados fictícios."""
from agamemnon import lote, pacotes


def _proc(tmp_path):
    docs = tmp_path / "omnius" / "documentos" / "99999000001202600"
    docs.mkdir(parents=True)
    (docs / "1.txt").write_text("AUTO DE INFRAÇÃO nº 123456-B lavrado em 10/01/2020 contra Fulano.", encoding="utf-8")
    (docs / "2.txt").write_text("x" * 5000 + " foi reconhecida a prescrição intercorrente " + "y" * 5000, encoding="utf-8")
    (docs / "3.txt").write_text("texto secreto que não devia aparecer", encoding="utf-8")
    (docs / "4.txt").write_text("Decisão de julgamento: homologo o auto de infração.", encoding="utf-8")
    (docs / "5.txt").write_text("Despacho final: arquive-se.", encoding="utf-8")
    velho = r"C:\Users\Fulano\Desktop\Agamemnon-dados\omnius\documentos\99999000001202600"
    d = lambda o, sei, tit, sit="baixado": {
        "ordem": str(o), "sei": sei, "tipo": "DOCUMENTO", "titulo": tit, "data": "2020-01-10", "unidade": "UC-X",
        "situacao": sit, "inacessivel_por": "", "texto": f"{velho}\\{o}.txt"}
    return {"processo": "99999.000001/2026-00", "processo_numeros": "99999000001202600", "tipo_processo": "Auto de Infração",
            "documentos": [d(1, "1000001", "Auto de Infração 123456-B"), d(2, "1000002", "Memorando 5"),
                           d(3, "1000003", "Parecer 9", sit="NÃO OBTEVE ACESSO"), d(4, "1000004", "Decisão de Julgamento 3"),
                           d(5, "1000005", "Despacho 7")],
            "andamentos": [{"data_hora": "2020-01-10 10:00", "unidade": "UC-X", "descricao": "Processo recebido"}]}, \
        tmp_path / "omnius" / "documentos"


def test_pacote_inteiro_trechos_e_sem_inacessivel(tmp_path):
    proc, docs = _proc(tmp_path)
    texto, res = pacotes.montar(proc, docs)
    assert "AUTO DE INFRAÇÃO nº 123456-B" in texto and "· INTEIRO" in texto
    assert "SÓ TRECHOS" in texto and "prescrição intercorrente" in texto and "x" * 2000 not in texto
    assert "texto secreto" not in texto and "Parecer 9" not in texto     # sem acesso não entra
    assert res["fora"] == 1 and res["inteiros"] == 3 and res["em_trechos"] == 1
    assert texto.index("arquive-se") < texto.index("homologo") < texto.index("123456-B lavrado")   # recente primeiro
    prior, _ = pacotes.montar(proc, docs, "prioridade")
    assert prior.index("homologo") < prior.index("arquive-se")           # decisão antes dos demais
    direta, _ = pacotes.montar(proc, docs, "direta")
    assert direta.index("123456-B lavrado") < direta.index("arquive-se")


def test_pacote_da_revisao_so_traz_o_que_importa(tmp_path):
    proc, docs = _proc(tmp_path)
    foco = pacotes.foco_de(["p11"], set())
    texto, _ = pacotes.montar(proc, docs, "recente", foco)
    assert "homologo" in texto and "arquive-se" in texto                # decisão pelo título; último sempre
    assert "123456-B lavrado" not in texto and "Auto de Infração 123456-B" in texto   # só no índice
    citado, _ = pacotes.montar(proc, docs, "recente", pacotes.foco_de(["p11"], {"1000001"}))
    assert "123456-B lavrado" in citado                                 # citado pela leitura volta inteiro
    prescr, _ = pacotes.montar(proc, docs, "recente", pacotes.foco_de(["p10"], set()))
    assert "prescrição intercorrente" in prescr and "x" * 2000 not in prescr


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


def test_evidencia_confere_com_tolerancia(tmp_path):
    proc, docs = _proc(tmp_path)
    texto, _ = pacotes.montar(proc, docs)
    t = lote.Texto(texto)
    r = {"valor": "123456-B", "sei": ["1000001"], "evidencia": "AUTO DE INFRAÇÃO   nº 123456-B", "confianca": "alta"}
    assert lote.confere(r, t, {"1000001"})
    assert lote.confere({**r, "evidencia": "Decisão de julgamento: homologo o auto de infracao!"}, t, {"1000001"})
    assert not lote.confere({**r, "evidencia": "auto nº 999 cancelado por decisão da presidência"}, t, {"1000001"})
    assert not lote.confere({**r, "sei": ["5555555"]}, t, {"1000001"})
    assert lote.confere({**r, "valor": "", "evidencia": ""}, t, set())


def _r(valor, conf="alta"):
    return {"valor": valor, "detalhe": "", "sei": [], "evidencia": "", "confianca": conf, "obs": ""}


def test_revisao_reforcada_quando_diverge_do_gaijul():
    a = {f"p{n}": _r("") for n in lote.NUMS} | {"p03": _r("não"), "p02": _r("123456-B"), "p11": _r("HOMOLOGADO")}
    b = dict(a)
    resp = {"p03_embargo": "sim", "p03_fonte": "gaijul", "p02_numero_ai": "123456-B", "p02_fonte": "gaijul",
            "p11_decisao_1a": "sem julgamento registrado", "p11_fonte": "gaijul"}
    itens = lote.itens_de_revisao(a, b, resp, {}, {})
    p03 = next(i for i in itens if i["pergunta"] == "p03")
    assert p03["reforcada"] and "GAIJUL" in p03["motivo"] and p03["referencia"]["fonte"] == "GAIJUL"
    assert not any(i["pergunta"] == "p02" for i in itens)       # concorda com o GAIJUL: não revisa
    p11 = next(i for i in itens if i["pergunta"] == "p11")
    assert p11["reforcada"] and p11["julgamento"]


def test_revisao_quando_leituras_discordam_e_consolidacao():
    a = {f"p{n}": _r("") for n in lote.NUMS} | {"p17": _r("sim")}
    b = {f"p{n}": _r("") for n in lote.NUMS} | {"p17": _r("não")}
    itens = lote.itens_de_revisao(a, b, {}, {}, {})
    assert [i["pergunta"] for i in itens] == ["p17"] and not itens[0]["reforcada"]
    rev = {"p17": {"pergunta": "p17", "valor": "sim", "detalhe": "", "sei": ["1000002"], "evidencia": "Relatório",
                   "confianca": "alta", "decisao": "leitura_a", "motivo": "há o relatório"}}
    linha = lote.consolidar({"processo": "99999.000001/2026-00", "processo_numeros": "99999000001202600", "ano": "2026"},
                            a, b, rev, itens, {}, "piloto")
    assert linha["p17_valor"] == "sim" and linha["p17_fonte"] == "revisão (Sonnet)" and linha["p17_revisao"] == "leitura_a"
    assert set(lote.COLUNAS) == set(linha)
    itens_r = [dict(itens[0], reforcada=True)]
    linha_s = lote.consolidar({"processo": "99999.000001/2026-00", "processo_numeros": "99999000001202600", "ano": "2026"},
                              a, b, rev, itens_r, {}, "caixa", "Sonnet")
    assert linha_s["p17_fonte"] == "revisão reforçada (Sonnet)"


def test_escolha_por_prioridade_e_ano():
    tabela = [{"processo_numeros": f"9999900000{i:02d}2026{i:02d}", "ano": str(2018 + i % 8)} for i in range(32)]
    resp = {p["processo_numeros"]: {"p01_e_auto": "sim" if i % 3 else "não", "p03_diverge": "sim" if i < 10 else ""}
            for i, p in enumerate(tabela)}
    todos = lote.escolher(tabela, resp, desde=2022)
    assert all(int(p["ano"]) >= 2022 for p in todos)
    autos = [lote.e_auto(resp[p["processo_numeros"]]) for p in todos]
    assert autos == sorted(autos, reverse=True)                  # autos primeiro
    anos_autos = [int(p["ano"]) for p in todos if lote.e_auto(resp[p["processo_numeros"]])]
    assert anos_autos == sorted(anos_autos)                      # do ano mais antigo do escopo ao mais novo
    piloto = lote.escolher(tabela, resp, 6, 2022)
    assert len(piloto) == 6 and all(lote.e_auto(resp[p["processo_numeros"]]) for p in piloto)
    assert piloto == lote.escolher(tabela, resp, 6, 2022)        # estável


def test_revisao_enxuta_so_com_conflito():
    a = {f"p{n}": _r("") for n in lote.NUMS} | {"p17": _r("sim", "baixa"), "p03": _r("sim"), "p04": _r("não")}
    b = {f"p{n}": _r("") for n in lote.NUMS} | {"p17": _r("sim"), "p03": _r("sim"), "p04": _r("sim")}
    resp = {"p03_embargo": "não", "p03_fonte": "gaijul"}
    cheia = {i["pergunta"] for i in lote.itens_de_revisao(a, b, resp, {"p17": False}, {})}
    enx = lote.itens_de_revisao(a, b, resp, {"p17": False}, {}, enxuta=True)
    assert "p17" in cheia and "p17" not in {i["pergunta"] for i in enx}    # só confiança/evidência: não revisa
    assert {i["pergunta"] for i in enx} == {"p03", "p04"}                  # GAIJUL diverge; A e B discordam
    assert next(i for i in enx if i["pergunta"] == "p03")["reforcada"]


def test_revisao_com_teto_compacta_andamentos(tmp_path):
    proc, docs = _proc(tmp_path)
    proc["andamentos"] = [{"data_hora": f"2015-01-{d:02d} 10:00", "unidade": "UC-X",
                           "descricao": "Processo remetido pela unidade " + "z" * 140} for d in range(1, 29)]
    proc["andamentos"][5]["descricao"] = "Decisão de julgamento homologada"
    foco = pacotes.foco_de(["p11"], set())
    cheio, _ = pacotes.montar(proc, docs, "recente", foco)
    compacto, _ = pacotes.montar(proc, docs, "recente", foco, teto_pacote=6_000)
    assert "z" * 100 in cheio and "z" * 100 not in compacto
    assert "Decisão de julgamento homologada" in compacto                 # andamento com palavra-chave fica
    assert all(f"2015-01-{d:02d}" in compacto for d in range(1, 29))     # todas as datas ficam


def test_escolha_ate_e_so_fiscalizacao():
    tabela = [{"processo_numeros": f"9999900000{i:02d}2026{i:02d}", "ano": str(2018 + i % 8)} for i in range(32)]
    resp = {p["processo_numeros"]: {"p01_e_auto": "sim" if i % 3 else "não"} for i, p in enumerate(tabela)}
    antigos = lote.escolher(tabela, resp, ate=2021)
    assert antigos and all(int(p["ano"]) <= 2021 for p in antigos)
    assert any(not lote.e_auto(resp[p["processo_numeros"]]) for p in antigos)
    fisc = lote.escolher(tabela, resp, ate=2021, so_fiscalizacao=True)
    assert fisc and all(lote.e_auto(resp[p["processo_numeros"]]) for p in fisc)
    assert len(fisc) == sum(lote.e_auto(resp[p["processo_numeros"]]) for p in antigos)


def test_pacote_aperta_ate_caber_no_teto(tmp_path):
    proc, docs = _proc(tmp_path)
    pasta = docs / "99999000001202600"
    (pasta / "6.txt").write_text("Termo de embargo " + "t" * 30_000, encoding="utf-8")
    (pasta / "1.txt").write_text("AUTO DE INFRAÇÃO nº 123456-B " + "a" * 30_000, encoding="utf-8")
    novo = dict(proc["documentos"][0], ordem="0", sei="1000006", titulo="Termo de Embargo 2",
                texto=str(pasta / "6.txt"))
    proc["documentos"].append(novo)
    livre, r0 = pacotes.montar(proc, docs)
    assert r0["aperto"] == 0 and "t" * 25_000 in livre
    for ordem in ("recente", "prioridade"):
        texto, r = pacotes.montar(proc, docs, ordem, teto_pacote=45_000)
        assert len(texto) <= 45_000 and r["aperto"] > 0
        assert "a" * 25_000 in texto                 # o auto (central) continua inteiro
        assert "t" * 25_000 not in texto and "CORTADO" in texto   # o termo (não central) é cortado
    a, ra = pacotes.montar(proc, docs, "recente", teto_pacote=45_000)
    b, rb = pacotes.montar(proc, docs, "prioridade", teto_pacote=45_000)
    sem_tam = lambda r: {k: v for k, v in r.items() if k != "caracteres"}   # o rótulo da ordem muda o tamanho
    assert sem_tam(ra) == sem_tam(rb)                          # mesmo conteúdo nas duas ordens
    sem_rotulo = lambda t: sorted(l for l in t.splitlines() if not l.startswith("== TEXTO"))
    assert sem_rotulo(a) == sem_rotulo(b)


def test_por_pergunta_preenche_o_que_faltou():
    d = lote.por_pergunta({"respostas": [{"pergunta": "p03", **_r("sim")}]})
    assert list(d) == [f"p{n}" for n in lote.NUMS] and d["p03"]["valor"] == "sim"
    assert d["p01"]["confianca"] == "sem_evidencia" and lote.por_pergunta(None) is None


def test_alertas_sem_auto_fora_do_gaijul_e_ausencia(tmp_path):
    linha = {c: "" for c in lote.COLUNAS} | {"processo_numeros": "99999000001202600", "p01_valor": "não",
                                              "p03_valor": "não", "p04_valor": "não", "p04_evidencia": "Termo de apreensão 5",
                                              "p17_valor": "sim"}
    resp = {"p01_e_auto": "sim", "gaijul_autos": "0"}
    al = lote.alertas(linha, resp)
    assert lote.SEM_AUTO in al and lote.FORA_GAIJUL in al and f"2 {lote.POR_AUSENCIA}" in al
    assert lote.alertas(linha | {"p01_valor": "sim", "p03_valor": "sim"}, {"p01_e_auto": "sim", "gaijul_autos": "1"}) == ""
    arq = tmp_path / "modelo-respostas-x.csv"
    lote.gravar([linha | {"alertas": ""}], arq)
    assert lote.remarcar(arq, {"99999000001202600": resp}) == 1
    import csv
    assert lote.SEM_AUTO in next(csv.DictReader(arq.open(encoding="utf-8-sig"), delimiter=";"))["alertas"]
