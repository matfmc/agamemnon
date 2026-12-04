"""Saída da revisão de prescrição: planilha com o antigo e o novo, e os relatórios dos prescritos.

    uv run python -m agamemnon.prescricao_revisao_saida "EI CT Itaituba" --planilha <consolidado.xlsx> --rodada <nome>

Não altera a planilha consolidada de origem. Grava, na pasta da caixa:

- `consolidado-processos-<caixa>-<data>-revisao-prescricao.xlsx`: a planilha de origem inteira, com as
  colunas "Nova – ..." no fim das abas de autos e de embargos sem auto (só os processos revisados têm
  valor; as colunas antigas ficam como estavam) e quatro abas novas: "Revisão prescrição" (antigo e
  novo lado a lado, com "Mudou?"), "Divergências", "Marcos (revisão)" e "Revisão – Fontes". A chave
  é a coluna "Processo", para a planilha poder ir ao SharePoint ao lado da atual, sem substituí-la;
- `prescricao/revisao-<rodada>/relatorios/`: um .docx por processo com prescrição, no formato do
  Relatório de Análise de Prescrição (minuta para conferência).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

from . import config
from .caixa import _pasta
from .prescricao_revisao import ABAS, _digitos, conferir

NOVAS = [
    ("Nova – Motivo da revisão", lambda r: "; ".join(r["motivos"])),
    ("Nova – Tipo do caso", lambda r: r["resposta"]["tipo_caso"]),
    ("Nova – Prescrição intercorrente", lambda r: r["resposta"]["intercorrente"]["situacao"]),
    ("Nova – Data da intercorrente", lambda r: r["resposta"]["intercorrente"]["data_consumacao"]),
    ("Nova – Data da intercorrente com a suspensão covid", lambda r: r["resposta"]["intercorrente"]["data_consumacao_com_suspensao_covid"]),
    ("Nova – Intercorrente: início da paralisação", lambda r: r["resposta"]["intercorrente"]["ato_inicio"]),
    ("Nova – Intercorrente: ato seguinte", lambda r: r["resposta"]["intercorrente"]["ato_seguinte"]),
    ("Nova – Prescrição propriamente dita", lambda r: r["resposta"]["propriamente_dita"]["situacao"]),
    ("Nova – Data da propriamente dita", lambda r: r["resposta"]["propriamente_dita"]["data_consumacao"]),
    ("Nova – Data da propriamente dita com a suspensão covid", lambda r: r["resposta"]["propriamente_dita"]["data_consumacao_com_suspensao_covid"]),
    ("Nova – Propriamente dita: início do prazo", lambda r: r["resposta"]["propriamente_dita"]["ato_inicio"]),
    ("Nova – Propriamente dita: ato seguinte", lambda r: r["resposta"]["propriamente_dita"]["ato_seguinte"]),
    ("Nova – Prescrição executória", lambda r: r["resposta"]["executoria"]["situacao"]),
    ("Nova – Prazo prescricional (anos)", lambda r: _prazo(r)),
    ("Nova – Artigos e fundamento do prazo", lambda r: f"{r['resposta']['prazo']['artigos']} · {r['resposta']['prazo']['fundamento']}"),
    ("Nova – Ainda cabe novo auto?", lambda r: _junta(r["resposta"]["cabe_novo_auto"]["resposta"], r["resposta"]["cabe_novo_auto"]["ate"])),
    ("Nova – Próximo vencimento da intercorrente", lambda r: r["resposta"]["intercorrente"]["proximo_vencimento"]),
    ("Nova – Próximo vencimento da propriamente dita", lambda r: r["resposta"]["propriamente_dita"]["proximo_vencimento"]),
    ("Nova – Julgamento de 1ª instância", lambda r: _ato(r["resposta"]["julgamentos"]["primeira"])),
    ("Nova – Julgamento de 2ª instância", lambda r: _ato(r["resposta"]["julgamentos"]["segunda"])),
    ("Nova – Trânsito em julgado", lambda r: _ato(r["resposta"]["julgamentos"]["transito_em_julgado"])),
    ("Nova – Ciência da lavratura", lambda r: _ato(r["resposta"]["julgamentos"]["ciencia_lavratura"])),
    ("Nova – Encaminhado para dívida ativa", lambda r: _junta("sim" if r["resposta"]["divida_ativa"]["encaminhado"] else "não",
                                                            r["resposta"]["divida_ativa"]["data"], r["resposta"]["divida_ativa"]["sei"])),
    ("Nova – Decisão de prescrição no processo", lambda r: _decisao(r["resposta"]["decisao_prescricao_no_processo"])),
    ("Nova – Vícios e OJN 32", lambda r: " | ".join(f"{v['ato']} ({v['natureza']}; OJN itens {v['itens_ojn']})" for v in r["resposta"]["vicios"])),
    ("Nova – Divergências confirmadas na planilha", lambda r: " | ".join(f"{d['campo']}: {d['valor_planilha']} → {d['valor_documentos']}"
                                                                         for d in r["resposta"]["divergencias_planilha"] if d["confirmada"])),
    ("Nova – Conta do programa bate?", lambda r: _bate(r)),
    ("Nova – Confiança", lambda r: r["resposta"]["confianca"]),
    ("Nova – Lacunas", lambda r: " | ".join(r["resposta"]["lacunas"])),
    ("Nova – Relatório de Análise de Prescrição", lambda r: r.get("_relatorio", "")),
    ("Nova – Rodada", lambda r: r["rodada"]),
]
COMPARA = [  # (antigo na planilha, nova)
    ("Prescrição intercorrente", "Nova – Prescrição intercorrente"),
    ("Data da intercorrente", "Nova – Data da intercorrente"),
    ("Prescrição propriamente dita", "Nova – Prescrição propriamente dita"),
    ("Data da propriamente dita", "Nova – Data da propriamente dita"),
    ("Prazo prescricional (anos)", "Nova – Prazo prescricional (anos)"),
    ("Ainda cabe novo auto?", "Nova – Ainda cabe novo auto?"),
    ("P11 Decisão de julgamento de 1ª instância", "Nova – Julgamento de 1ª instância"),
    ("P13 Data da decisão de julgamento", "Nova – Julgamento de 1ª instância"),
]


def _junta(*v) -> str:
    return " · ".join(str(x) for x in v if x)


def _ato(a: dict) -> str:
    return _junta(a.get("resultado"), a.get("data"), f"SEI {a['sei']}" if a.get("sei") else "")


def _decisao(d: dict) -> str:
    return _junta(d["modalidade"], d["data"], d["autoridade"], f"SEI {d['sei']}" if d.get("sei") else "") if d["existe"] else "não"


def _prazo(r: dict) -> str:
    p = r["resposta"]["prazo"]
    return str(p["anos_min"]) if p["anos_min"] == p["anos_max"] else f"{p['anos_min']} a {p['anos_max']}"


def _bate(r: dict) -> str:
    c = r.get("conferencia") or {}
    ruins = [k.replace("conta_", "").replace("_bate", "") for k, v in c.items() if k.endswith("_bate") and v == "não"]
    if not c:
        return "sem conta (situação indeterminada ou não se aplica)"
    return "sim" if not ruins else "não: " + ", ".join(ruins)


def _situacao(v) -> str:
    v = str(v or "").strip().lower()
    return "prescrito" if v == "prescrito" else ("não prescrito" if v == "não prescrito" else v)


def ler_respostas(destino: Path) -> dict[str, dict]:
    saida = {}
    for f in sorted((destino / "respostas").glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        if r.get("schema_ok"):
            r["conferencia"] = conferir(r["resposta"])   # a conta é refeita com a regra atual
            saida[r["processo"]] = r
    return saida


def prescrito(r: dict) -> bool:
    x = r["resposta"]
    return "prescrito" in (x["intercorrente"]["situacao"], x["propriamente_dita"]["situacao"], x["executoria"]["situacao"])


# ---------------------------------------------------------------- relatório

def relatorio_docx(r: dict, arquivo: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    x, rel = r["resposta"], r["resposta"]["relatorio"]
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    aviso = doc.add_paragraph("MINUTA GERADA AUTOMATICAMENTE PARA CONFERÊNCIA (revisão de prescrição, "
                              f"rodada {r['rodada']}). Conferir datas e documentos nos autos antes de assinar.")
    aviso.runs[0].italic = True
    t = doc.add_paragraph(f"RELATÓRIO DE ANÁLISE DE PRESCRIÇÃO – Auto de Infração nº {x['auto']['numero'] or '___'}")
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    t.runs[0].bold = True
    doc.add_paragraph(f"Processo SEI: {r['processo']}")
    doc.add_paragraph(f"ASSUNTO: Análise quanto à prescrição do AI {x['auto']['numero'] or '___'}")
    doc.add_heading("Introdução", level=2)
    doc.add_paragraph(rel["introducao"])
    if x["auto"]["cautelares"]:
        doc.add_paragraph("No auto de infração consta a aplicação da(s) medida(s) cautelar(es) de:")
        for c in x["auto"]["cautelares"]:
            doc.add_paragraph(f"{c['tipo'].capitalize()}: {c['descricao']}" + (f" (SEI {c['sei']})" if c["sei"] else ""), style="List Bullet")
    doc.add_heading("Identificação da Prescrição", level=2)
    doc.add_paragraph("Histórico dos principais marcos temporais do processo e resumo da prescrição")
    for h in rel["historico"]:
        doc.add_paragraph(h)
    doc.add_paragraph(rel["conclusao"])
    doc.add_paragraph(
        "Art. 21. Prescreve em cinco anos a ação da administração objetivando apurar a prática de infrações contra o meio "
        "ambiente, contada da data da prática do ato, ou, no caso de infração permanente ou continuada, do dia em que esta "
        "tiver cessado. (...) § 2º Incide a prescrição no procedimento de apuração do auto de infração paralisado por mais de "
        "três anos, pendente de julgamento ou despacho, cujos autos serão arquivados de ofício ou mediante requerimento da parte "
        "interessada, sem prejuízo da apuração da responsabilidade funcional decorrente da paralisação. (Decreto 6.514/2008)"
    ).runs[0].italic = True
    doc.add_heading("Quadro Sintético da Prescrição", level=2)
    tipos = rel["quadro_tipo"].lower()
    marca = lambda k: "X" if k in tipos else " "
    linhas = [("Autuado", x["auto"]["autuado"]), ("CPF/CNPJ", x["auto"]["cpf_cnpj_mascarado"]),
              ("Processo Administrativo", r["processo"]),
              ("Tipo da Prescrição", f"Intercorrente ({marca('intercorrente')})  P. Dita ({marca('propriamente')})  Executória ({marca('execut')})"),
              ("Data da Prescrição", rel["quadro_data"]),
              ("Medidas Cautelares", ("Sim (X) Não ( ) – " + "; ".join(c["tipo"] for c in x["auto"]["cautelares"]))
               if x["auto"]["cautelares"] else "Sim ( ) Não (X)")]
    tab = doc.add_table(rows=0, cols=2)
    tab.style = "Table Grid"
    for a, b in linhas:
        c = tab.add_row().cells
        c[0].text, c[1].text = a, b or ""
    doc.add_heading("Conclusão", level=2)
    doc.add_paragraph("Sugere-se:")
    for s in rel["sugestoes"]:
        doc.add_paragraph(s, style="List Bullet")
    doc.add_paragraph("Estas são as informações que submeto à consideração superior.")
    doc.add_heading("Anexo – Quadro dos documentos e marcos interruptivos", level=2)
    doc.add_paragraph("Fontes: Quadro Sintético - Prescrição Processo AI ICMBio (QUADRO INTERRUPÇÃO DA PRESCRIÇÃO.PDF); "
                      "Quadro - Prazos Prescricionais acima de 5 anos; OJN PFE/ICMBio nº 32/2021. "
                      f"Prazo: {x['prazo']['artigos']} – {x['prazo']['fundamento']}")
    tab = doc.add_table(rows=1, cols=7)
    tab.style = "Table Grid"
    for c, h in zip(tab.rows[0].cells, ["Data", "SEI", "Documento", "Item", "Interc.", "P. dita", "Dias desde o marco anterior (interc. / p. dita)"]):
        c.text = h
    ult_i = ult_q = None
    for m in sorted(x["marcos"], key=lambda m: m["data"] or "9999"):
        d = _d(m["data"])
        di = (d - ult_i).days if d and ult_i else ""
        dq = (d - ult_q).days if d and ult_q else ""
        c = tab.add_row().cells
        c[0].text = m["data"]
        c[1].text = m["sei"]
        c[2].text = f"{m['documento']} – {m['justificativa']}"
        c[3].text = m["item_quadro"]
        c[4].text = f"{m['quadro_intercorrente']} → {m['conta_intercorrente']}"
        c[5].text = f"{m['quadro_propriamente_dita']} → {m['conta_propriamente_dita']}"
        c[6].text = f"{di} / {dq}"
        if d and m["conta_intercorrente"] == "S":
            ult_i = d
        if d and m["conta_propriamente_dita"] == "S":
            ult_q = d
    if x["lacunas"]:
        doc.add_heading("Lacunas", level=3)
        for l in x["lacunas"]:
            doc.add_paragraph(l, style="List Bullet")
    doc.save(arquivo)


def _d(v: str) -> date | None:
    try:
        return datetime.strptime(v[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------- planilha

def gravar_planilha(origem: Path, resp: dict[str, dict], saida: Path) -> dict:
    from openpyxl import load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = load_workbook(origem)
    verde = PatternFill("solid", fgColor="E2EFDA")
    amarelo = PatternFill("solid", fgColor="FFF2CC")
    contagem = {"linhas com valor novo": 0}
    antigos: dict[str, dict] = {}
    for aba, linha_cab in ABAS:
        ws = wb[aba]
        cab = [c.value for c in ws[linha_cab]]
        col_proc = cab.index("Processo") + 1
        ini = ws.max_column + 1
        for i, (nome, _) in enumerate(NOVAS):
            c = ws.cell(row=linha_cab, column=ini + i, value=nome)
            c.font = Font(bold=True)
            c.fill = verde
        for linha in range(linha_cab + 1, ws.max_row + 1):
            p = ws.cell(row=linha, column=col_proc).value
            if not p:
                continue
            p = str(p).strip()
            antigos[p] = {cab[j]: ws.cell(row=linha, column=j + 1).value for j in range(len(cab)) if cab[j]}
            antigos[p]["_aba"] = aba
            r = resp.get(p)
            if not r:
                continue
            contagem["linhas com valor novo"] += 1
            for i, (_, f) in enumerate(NOVAS):
                ws.cell(row=linha, column=ini + i, value=f(r))

    # antigo e novo lado a lado
    ws = wb.create_sheet("Revisão prescrição")
    cab = ["Processo", "Aba", "Mudou?"]
    for a, n in COMPARA:
        cab += [f"Antes – {a}", n]
    cab += ["Nova – Divergências confirmadas na planilha", "Nova – Conta do programa bate?", "Nova – Confiança",
            "Nova – Relatório de Análise de Prescrição", "Nova – Motivo da revisão"]
    ws.append(cab)
    for c in ws[1]:
        c.font = Font(bold=True)
    f_nova = dict(NOVAS)
    mudou_n = 0
    for p, r in sorted(resp.items()):
        a = antigos.get(p, {})
        mud = []
        if _situacao(a.get("Prescrição intercorrente")) != r["resposta"]["intercorrente"]["situacao"]:
            mud.append("intercorrente")
        if _situacao(a.get("Prescrição propriamente dita")) != r["resposta"]["propriamente_dita"]["situacao"]:
            mud.append("propriamente dita")
        if any(d["confirmada"] for d in r["resposta"]["divergencias_planilha"]):
            mud.append("outras colunas")
        mudou_n += bool(mud)
        linha = [p, a.get("_aba", ""), ("sim: " + ", ".join(mud)) if mud else "não"]
        for ca, cn in COMPARA:
            v = a.get(ca)
            linha += [v.date().isoformat() if isinstance(v, datetime) else v, f_nova[cn](r)]
        linha += [f_nova[k](r) for k in ("Nova – Divergências confirmadas na planilha", "Nova – Conta do programa bate?",
                                         "Nova – Confiança", "Nova – Relatório de Análise de Prescrição", "Nova – Motivo da revisão")]
        ws.append(linha)
        if mud:
            ws.cell(row=ws.max_row, column=3).fill = amarelo
    contagem["processos em que algo mudou"] = mudou_n

    ws = wb.create_sheet("Divergências")
    ws.append(["Processo", "Campo", "Valor na planilha", "Valor pelos documentos", "Planilha errada?", "SEI", "Comentário"])
    n = 0
    for p, r in sorted(resp.items()):
        for d in r["resposta"]["divergencias_planilha"]:
            ws.append([p, d["campo"], d["valor_planilha"], d["valor_documentos"], "sim" if d["confirmada"] else "não", d["sei"], d["comentario"]])
            n += d["confirmada"]
    contagem["divergências confirmadas"] = n

    ws = wb.create_sheet("Marcos (revisão)")
    ws.append(["Processo", "Data", "SEI", "Documento", "Item do quadro", "Quadro: intercorrente", "Quadro: propriamente dita",
               "Conta na intercorrente", "Conta na propriamente dita", "Justificativa"])
    for p, r in sorted(resp.items()):
        for m in sorted(r["resposta"]["marcos"], key=lambda m: m["data"] or "9999"):
            ws.append([p, m["data"], m["sei"], m["documento"], m["item_quadro"], m["quadro_intercorrente"], m["quadro_propriamente_dita"],
                       m["conta_intercorrente"], m["conta_propriamente_dita"], m["justificativa"]])

    ws = wb.create_sheet("Revisão – Fontes")
    for linha in [
        ("Item", "De onde vem"),
        ("O que é", "Revisão da análise de prescrição (lote 1) em 03/12/2026, sem alterar as colunas antigas. As colunas novas "
                    "começam com 'Nova –' e só têm valor nos processos revisados."),
        ("Lote 1", "Processos com auto ou embargo que estavam em branco, sem conclusão, com confiança baixa do modelo, com "
                   "divergência lógica entre colunas, já prescritos, com anulação de atos, processo físico digitalizado ou "
                   "vencimento em menos de um ano. O motivo está em 'Nova – Motivo da revisão'."),
        ("Lote 2 (parcial)", "Os demais autos e embargos, por ano (2022, 2023, 2024, 2021, 2020...). Parado em 04/12/2026 depois "
                             "de 318 processos de 2022: a conclusão sobre a prescrição mudou em 1 só; as correções foram na "
                             "intimação para alegações finais (P18) e no próximo vencimento. Os demais ficaram sem revisão."),
        ("Como", "Claude Sonnet 5.5 (claude -p), um processo por vez, com o texto dos documentos já baixados do SEI (coleta de "
                 "23 e 24/11/2026), o prompt de análise de prescrição atualizado, o Quadro Sintético de interrupção (37 itens), "
                 "o Quadro de Prazos Prescricionais acima de 5 anos e a OJN PFE/ICMBio nº 32/2021."),
        ("Conta do programa", "O programa refaz os intervalos a partir dos marcos do modelo, sem a suspensão covid, e diz se "
                              "bate com a conclusão. 'não' pede conferência humana."),
        ("Suspensão covid", "Em aberto com a CGPRO: as datas vêm sem e com a suspensão de 23/03 a 20/07/2020 (MP 928/2020)."),
        ("Relatórios", "Minutas em .docx, uma por processo prescrito, na pasta indicada em 'Nova – Relatório de Análise de Prescrição'."),
        ("SharePoint", "Arquivo próprio: pode ir para o SharePoint ao lado da planilha atual, sem substituí-la. Chave: 'Processo'."),
    ]:
        ws.append(list(linha))
    for nome in ("Revisão prescrição", "Divergências", "Marcos (revisão)", "Revisão – Fontes"):
        for col in wb[nome].columns:
            wb[nome].column_dimensions[col[0].column_letter].width = 28
            for c in col[1:]:
                c.alignment = Alignment(wrap_text=False, vertical="top")
    wb.save(saida)
    return contagem


def rodar(origem: str, planilha: str, rodadas: list[str], pasta: str | None) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    resp, n_rel = {}, 0
    for rodada in rodadas:          # a rodada citada depois prevalece se o processo se repetir
        destino = da_caixa / "prescricao" / f"revisao-{rodada}"
        esta = ler_respostas(destino)
        pasta_rel = destino / "relatorios"
        pasta_rel.mkdir(exist_ok=True)
        for p, r in esta.items():
            if prescrito(r) and r["resposta"]["relatorio"]["aplica"]:
                arq = pasta_rel / f"relatorio-prescricao-{_digitos(p)}.docx"
                relatorio_docx(r, arq)
                r["_relatorio"] = str(arq)
                n_rel += 1
        print(f"{rodada}: {len(esta)} respostas válidas")
        resp.update(esta)
    hoje = date.today().isoformat()
    saida = da_caixa / f"consolidado-processos-{re.sub(r'\s+', '-', origem)}-{hoje}-revisao-prescricao.xlsx"
    contagem = gravar_planilha(Path(planilha), resp, saida)
    print(f"{len(resp)} respostas válidas · {n_rel} relatórios · {contagem}")
    print(f"planilha: {saida}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("origem")
    ap.add_argument("--planilha", required=True)
    ap.add_argument("--rodada", required=True, nargs="+", help="uma ou mais rodadas (lote 1, lote 2...)")
    ap.add_argument("--pasta")
    a = ap.parse_args(argv)
    return rodar(a.origem, a.planilha, a.rodada, a.pasta)


if __name__ == "__main__":
    sys.exit(main())
