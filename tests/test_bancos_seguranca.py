"""Conexão SQLite de um fluxo não alcança os arquivos internos do Cloud."""

from __future__ import annotations

import pytest

from app import bancos, modelos_prontos


@pytest.mark.parametrize("caminho", ["bases/principal.db", "cloud.db", "bases/../cloud.db"])
def test_arquivo_interno_nao_vira_conexao(cliente, caminho):
    corpo = {"nome": "espia", "tipo": "banco", "dados": {"tipo": "sqlite", "arquivo": caminho}}
    assert cliente.post("/api/credenciais", json=corpo).status_code == 400


@pytest.mark.parametrize("caminho", ["cloud.db", "./cloud.db"])
def test_conexao_antiga_para_o_banco_do_cloud_para_de_abrir(caminho):
    with (
        pytest.raises(ValueError, match="interno"),
        bancos.conectar({"tipo": "sqlite", "arquivo": caminho}),
    ):
        pass


def test_attach_bloqueado_e_o_resto_continua():
    exemplo = {"tipo": "sqlite", "arquivo": modelos_prontos.criar_banco_exemplo()["arquivo"]}
    sql = "ATTACH DATABASE 'cloud.db' AS x"
    with pytest.raises(ValueError, match="não é permitido"):
        bancos.executar_banco({"acao": "executar", "sql": sql}, exemplo)
    apaga = {"acao": "executar", "sql": "DELETE FROM clientes WHERE id = 1"}
    assert bancos.executar_banco(apaga, exemplo)["linhas_afetadas"] == 1
