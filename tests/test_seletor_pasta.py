"""Escolha da pasta de salvamento pela janela do Windows, nas rodadas que baixam do SEI."""
from pathlib import Path

import pytest

from agamemnon import config


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ESTADO", tmp_path / "estado")
    monkeypatch.setattr(config, "_LEMBRETE", tmp_path / "estado" / "pasta-de-salvamento.txt")
    monkeypatch.setattr(config, "_seletor_ligado", lambda: True)
    antes = config.DADOS
    yield tmp_path
    config.definir_dados(antes)


def test_pasta_escolhida_na_janela_vale_e_fica_lembrada(estado, monkeypatch):
    destino = estado / "dados"
    monkeypatch.setattr(config, "_selecionar_pasta", lambda inicial: destino)
    assert config.escolher_dados(seletor=True) == destino
    assert config.OMNIUS_DADOS == destino / "omnius"
    assert config._LEMBRETE.read_text(encoding="utf-8") == str(destino)


def test_cancelar_a_janela_nao_baixa_nada(estado, monkeypatch):
    monkeypatch.setattr(config, "_selecionar_pasta", lambda inicial: None)
    with pytest.raises(SystemExit, match="cancelada"):
        config.escolher_dados(seletor=True)
    assert not config._LEMBRETE.exists()


def test_opcao_pasta_dispensa_a_janela(estado, monkeypatch):
    def nao_abrir(inicial):
        raise AssertionError("não devia abrir a janela")
    monkeypatch.setattr(config, "_selecionar_pasta", nao_abrir)
    destino = estado / "outra"
    assert config.escolher_dados(destino, seletor=True) == destino


def test_sem_janela_cai_na_pergunta_do_terminal(estado, monkeypatch):
    def sem_tela(inicial):
        raise RuntimeError("sem tela")
    monkeypatch.setattr(config, "_selecionar_pasta", sem_tela)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setattr(config, "DADOS", estado / "lembrada")
    assert config.escolher_dados(seletor=True) == estado / "lembrada"


def test_pasta_dentro_de_git_e_recusada(tmp_path):
    (tmp_path / ".git").mkdir()
    assert "repositório git" in config._problema(tmp_path / "dados")
    assert "caminho completo" in config._problema(Path("relativa"))
