"""Análise de prescrição, sem rede e sem modelo. Dados fictícios."""
from datetime import date

from agamemnon import prescricao as P


def test_classifica_pelo_quadro():
    c = P.classificar
    assert (c("Auto de Infração 036575-B (2149837)").item, c("Auto de Infração 1").quinq) == ("1", "S")
    assert c("Relatório de Fiscalização - Parte I 2152639").item == "2"
    assert c("Memorando Abertura de Processo 5 (2149835)").rotulo.startswith("Abertura")
    assert (c("Certidão de Testemunhas 2153585").inter, c("Certidão de Testemunhas 1").quinq) == ("S", "N")
    assert c("Certidão Negativa de Agravamento 3").item == "25"
    assert c("Julgamento - 1ª Instância 26 (4764374)").item == "32"
    assert c("Relatório Circunstanciado - 2ª Instância 119").item == "35"
    assert c("Edital de Notificação N° 008/2018_Alegações Finais (4389059)").item == "27"
    assert c("Informação _Consulta de Reincidência_IBAMA_ Of. 613 (4389063)").item == "6"
    assert c("Defesa Defesa e liberação de acesso").inter == "N"
    assert c("Correspondência Devolvida JR296493755BR").inter == "N"
    assert (c("Despacho Interlocutório 2169135").inter, c("Ofício 187 (2169071)").quinq) == ("?", "?")
    assert c("Parecer 00060/2018/SEPFE-CR3/PFE-ICMBIO/PGF/AGU").quinq == "?"     # "depende"
    assert c("E-mail 3370970").inter == "N" and c("Mapa da área embargada").inter == "N"
    assert c("Relatório de Análise de Prescrição 2").inter == "N"


def test_limite_dia_seguinte_e_suspensao_covid():
    assert P.limite(date(2022, 9, 19), 3) == date(2025, 9, 20)              # como no relatório real
    assert P.limite(date(2020, 4, 29), 3, suspensoes=False) == date(2023, 4, 30)
    assert P.limite(date(2020, 4, 29), 3) == date(2023, 4, 30) + (date(2020, 7, 20) - date(2020, 4, 29)).__class__(days=83)
    assert P.limite(date(2016, 1, 1), 3) == date(2019, 1, 2)                 # fora da suspensão


def _ato(d, titulo):
    return P.Ato(d, "", titulo, P.classificar(titulo))


def test_calcula_firme_e_depende():
    lav = _ato(date(2021, 8, 17), "Auto de Infração 1")
    atos = [lav, _ato(date(2021, 8, 21), "Relatório de Fiscalização 1"),
            _ato(date(2022, 9, 19), "Certidão 1"),
            _ato(date(2024, 1, 10), "Despacho Interlocutório 9"),
            _ato(date(2025, 12, 9), "Certidão 2")]
    r = P.calcular(atos, date(2026, 11, 24), (5, 5))
    inter = r["intercorrente"]
    assert inter["situacao"] == "depende de leitura"                        # o despacho decide
    assert [a.titulo for a in inter["decisivos"]] == ["Despacho Interlocutório 9"]
    assert inter["lapso"]["data"] == date(2025, 9, 20)
    sem_despacho = [a for a in atos if "Despacho" not in a.titulo]
    firme = P.calcular(sem_despacho, date(2026, 11, 24), (5, 5))["intercorrente"]
    assert firme["situacao"] == "prescrito" and firme["lapso"]["inicio"].titulo == "Certidão 1"
    curto = P.calcular(atos[:3], date(2023, 1, 1), (5, 5))
    assert curto["intercorrente"]["situacao"] == "não prescrito" and curto["quinquenal"]["situacao"] == "não prescrito"


def test_quinquenal_usa_a_faixa_do_artigo():
    atos = [_ato(date(2010, 1, 1), "Auto de Infração 1"), _ato(date(2010, 2, 1), "Relatório de Fiscalização 1")]
    assert P.calcular(atos, date(2016, 1, 1), (5, 5))["quinquenal"]["situacao"] == "prescrito"
    assert P.calcular(atos, date(2016, 1, 1), (12, 12))["quinquenal"]["situacao"] == "não prescrito"
    faixa = P.calcular(atos, date(2016, 1, 1), (5, 8))["quinquenal"]
    assert faixa["situacao"] == "depende de leitura"                        # 5 prescreve, 8 não


def _proc(docs):
    return {"processo": "99999.000001/2018-00", "processo_numeros": "99999000001201800", "ano": "2018",
            "documentos": [{"tipo": "DOCUMENTO", "sei": s, "titulo": t, "data": d, "situacao": "baixado"}
                           for s, t, d in docs], "andamentos": []}


def test_leitura_do_modelo_decide_e_anula():
    proc = _proc([("1", "Auto de Infração 1", "2018-01-10"), ("2", "Relatório de Fiscalização 1", "2018-01-12"),
                  ("3", "Despacho Interlocutório 3", "2019-06-01"), ("4", "Julgamento - 1ª Instância 9", "2020-01-10"),
                  ("5", "Decisão 187 (5)", "2022-12-01")])
    modelo = {"p20_valor": "2018-01-10"}
    r0, _ = P.analisar(proc, modelo, [], None, date(2023, 7, 1))
    assert r0["intercorrente"] == "depende de leitura" and r0["_ler"] == {"5"}      # só a decisão decide
    assert r0["quinquenal"] == "não prescrito"
    instrucao = {"item_quadro": "9", "tipo_ato": "Despacho que pede instrução", "interrompe_intercorrente": "S",
                 "interrompe_quinquenal": "S", "data_do_ato": "", "anula_atos": False, "atos_anulados": "",
                 "justificativa": "", "evidencia": ""}
    anula = dict(instrucao, item_quadro="36", tipo_ato="Decisão de 2ª instância", interrompe_quinquenal="N",
                 anula_atos=True, atos_anulados="julgamento de 1ª instância")
    lidos = {P.chave_doc(proc, "3"): instrucao, P.chave_doc(proc, "5"): anula}
    r, docs = P.analisar(proc, modelo, [], None, date(2023, 7, 1), lidos)
    assert r["documentos_lidos_pelo_modelo"] == 2 and r["_ler"] == set()
    assert r["intercorrente"] == "não prescrito"                                    # a decisão interrompe
    # com a anulação, despacho e julgamento não interrompem a quinquenal: conta do relatório de 2018
    assert r["anulacao"] and r["quinquenal"] == "prescrito" and r["quinquenal_desde"].startswith("12/01/2018")
    assert next(d for d in docs if d["sei"] == "3")["lido_pelo_modelo"] == "sim"


def test_proximo_vencimento_conservador_e_otimista():
    from datetime import timedelta
    hoje = date.today()
    lav = hoje - timedelta(days=800)          # vence em ~296 dias: faixa de 180 a 365
    proc = _proc([("1", "Auto de Infração 1", lav.isoformat()),
                  ("2", "Relatório de Fiscalização 1", (lav + (hoje - hoje)).isoformat()),
                  ("3", "Despacho Interlocutório 3", hoje.replace(year=hoje.year - 1).isoformat())])
    r, _ = P.analisar(proc, {"p20_valor": lav.isoformat()}, [], None, hoje)
    assert r["intercorrente"] == "não prescrito"
    assert r["vence_intercorrente"] == P.limite(lav, 3).isoformat()                 # o despacho "?" não conta
    assert r["vence_intercorrente_otimista"] == P.limite(hoje.replace(year=hoje.year - 1), 3).isoformat()
    assert r["vence_intercorrente_base"].endswith("Relatório de Fiscalização 1")
    assert r["vence_primeiro_tipo"] == "intercorrente" and r["urgencia"].startswith("3")    # ~1 ano
    assert "3" in r["_ler"]                                                         # o despacho decide a data
    transitado = _proc([("1", "Auto de Infração 1", lav.isoformat()),
                        ("2", "Certidão de Trânsito em Julgado 1", hoje.replace(year=hoje.year - 1).isoformat())])
    t, _ = P.analisar(transitado, {"p20_valor": lav.isoformat()}, [], None, hoje)
    assert "urgencia" not in t                                                       # transitou: não vence


def test_prazo_pelo_artigo_e_bioma(tmp_path):
    proc = {"documentos": []}
    assert P.artigos_e_prazo(proc, [{"artigo_1": "ART-91"}], None) == (["91"], "GAIJUL", (12, 12))
    assert P.artigos_e_prazo(proc, [{"artigo_1": "ART-50"}], None)[2] == (5, 5)
    amazonia = [{"artigo_1": "ART-49", "bioma_uc": "Amazônia"}]
    assert P.artigos_e_prazo(proc, amazonia, None)[2] == (5, 5)
    assert P.artigos_e_prazo(proc, [{"artigo_1": "ART-49", "bioma_uc": "Mata Atlântica"}], None)[2] == (8, 8)
    assert P.artigos_e_prazo(proc, [{"artigo_1": "ART-53"}], None)[2] == (5, 20)
    assert P.artigos_e_prazo(proc, [], None) == ([], "", (5, 5))
