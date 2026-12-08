"""Regras da Decisão de 1ª instância: rascunho -> minuta marcada. Dados fictícios."""
import pytest

from agamemnon import decisao

NUMERO = "99999000001202600"
EQUIPE = "Equipe de Julgamento Unificada de Primeira Instância"
RASCUNHO = f"""PROCESSO 99999.000001/2026-00
INTERESSADO: AUTOR NÃO IDENTIFICADO
TERMO DE EMBARGO: ABCD1234
UNIDADE DE CONSERVAÇÃO: PARQUE NACIONAL FICTÍCIO

Trata-se de processo instaurado a partir do Termo de Embargo ABCD1234 (SEI nº 1). Consta do termo:

“Desmatar 1,0 ha conforme mapa em anexo.”

Considerando que o julgamento é da {EQUIPE} – EJUNI;

Decide-se pela homologação do Termo de Embargo ABCD1234.

{EQUIPE}
EJUNI/CGPRO/ICMBio
"""

MARCADA = f"""PROCESSO 99999.000001/2026-00
INTERESSADO: AUTOR NÃO IDENTIFICADO
CPF: -------
AUTO DE INFRAÇÃO => TERMO DE EMBARGO: ABCD1234
UNIDADE DE CONSERVAÇÃO: PARQUE NACIONAL FICTÍCIO

Trata-se de processo instaurado a partir do **Termo de Embargo ABCD1234** (SEI nº 1). Consta do termo:

*“Desmatar 1,0 ha conforme mapa em anexo.”*

Considerando que o julgamento é da **{EQUIPE}** – EJUNI;

Decide-se pela homologação do **Termo de Embargo ABCD1234**.

**{EQUIPE}**
**EJUNI/CGPRO/ICMBio**
"""


def test_marca_como_no_piloto():
    r = decisao.ler(RASCUNHO, NUMERO)
    assert decisao.conferir(r) == []
    assert decisao.marcar(r) == MARCADA


def test_varios_termos_vao_para_a_linha_do_auto():
    texto = RASCUNHO.replace("TERMO DE EMBARGO: ABCD1234",
                             "TERMOS DE APREENSÃO: AAAA1111; BBBB2222\nTERMO DE EMBARGO: ABCD1234\n"
                             "TERMO DE DESTRUIÇÃO/INUTILIZAÇÃO: CCCC3333")
    texto = texto.replace("(SEI nº 1).", "(SEI nº 1), Termos de Apreensão AAAA1111 e BBBB2222 e "
                                         "Termo de Destruição/Inutilização CCCC3333.")
    marcada = decisao.marcar(decisao.ler(texto, NUMERO))
    assert ("AUTO DE INFRAÇÃO => TERMOS DE APREENSÃO | TERMO DE EMBARGO | TERMO DE DESTRUIÇÃO/INUTILIZAÇÃO: "
            "AAAA1111; BBBB2222 | ABCD1234 | CCCC3333") in marcada
    assert "**Termo de Destruição/Inutilização CCCC3333**" in marcada


def test_cpf_informado_e_preservado():
    texto = RASCUNHO.replace("INTERESSADO: AUTOR NÃO IDENTIFICADO", "INTERESSADO: FULANO\nCPF: 000.000.000-00")
    assert "CPF: 000.000.000-00" in decisao.marcar(decisao.ler(texto, NUMERO))


def test_conferencia_de_conteudo():
    sem_citacao = RASCUNHO.replace("“Desmatar 1,0 ha conforme mapa em anexo.”", "Desmatar 1,0 ha.")
    assert decisao.conferir(decisao.ler(sem_citacao, NUMERO)) == ["falta a descrição do termo citada entre aspas"]
    outro_termo = RASCUNHO.replace("TERMO DE EMBARGO: ABCD1234", "TERMO DE EMBARGO: ZZZZ9999")
    assert decisao.conferir(decisao.ler(outro_termo, NUMERO)) == ["o termo ZZZZ9999 da tabela não é citado no corpo"]
    with pytest.raises(decisao.RascunhoInvalido, match="processo"):
        decisao.ler(RASCUNHO, "99999000002202600")
    with pytest.raises(decisao.RascunhoInvalido, match="marcação"):
        decisao.ler(RASCUNHO.replace("Decide-se", "*Decide-se*"), NUMERO)


def test_preparar_pasta(tmp_path):
    (tmp_path / f"{NUMERO}.txt").write_text(RASCUNHO, encoding="utf-8")
    (tmp_path / "99999000002202600.txt").write_text(RASCUNHO, encoding="utf-8")   # de outro processo
    (tmp_path / "leia-me.txt").write_text("ignorado", encoding="utf-8")
    gravadas, problemas = decisao.preparar(tmp_path, tmp_path / "marcadas")
    assert [g.name for g in gravadas] == [f"{NUMERO}.txt"]
    assert gravadas[0].read_text(encoding="utf-8") == MARCADA
    assert list(problemas) == ["99999000002202600.txt"]
