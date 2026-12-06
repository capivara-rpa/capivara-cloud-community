"""Régua de cobrança: lembrete → PIX no vencimento → baixa automática ou aviso de atraso.

Roda o fluxo de verdade no banco de exemplo e "passa o tempo" retomando as esperas.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from app import bancos, connectors, db, jornadas, modelos_prontos
from app.config import PASTA_DADOS
from app.engine import executar_workflow


def _encerrar_esperas_pendentes() -> None:
    with db.conectar() as conn:
        conn.execute("UPDATE esperas SET status = 'concluida' WHERE status = 'aguardando'")


@pytest.fixture
def regua(monkeypatch):
    _encerrar_esperas_pendentes()  # "passar o tempo" não pode retomar jornadas de outros testes
    modelos_prontos.criar_banco_exemplo()
    for nome, tipo in [("smtp_regua", "smtp"), ("pp_regua", "pushinpay"), ("wa_regua", "whatsapp")]:
        if not db.obter_credencial(nome):
            db.criar_credencial(nome, tipo, {"x": "y"})
    estado = {"pago": False, "enviados": [], "pix": []}

    def email(config, *_resto):
        estado["enviados"].append(("email", config["assunto"], config["corpo"]))
        return {"ok": True}

    def whatsapp(config, *_resto):
        estado["enviados"].append(("whatsapp", config["template"], config["parametros"]))
        return {"ok": True}

    def pushinpay(config):
        estado["pix"].append(config["acao"])
        if config["acao"] == "criar_cobranca_pix":
            assert config["valor"] == 99.9
            return {"json": {"id": "tx-1", "qr_code": "PIXCOPIAECOLA"}}
        assert config["id"] == "tx-1"
        return {"json": {"status": "paid" if estado["pago"] else "created"}, "pago": estado["pago"]}

    monkeypatch.setattr(connectors, "_email_enviar", email)
    monkeypatch.setattr(connectors, "_whatsapp", whatsapp)
    monkeypatch.setattr(connectors, "executar_pushinpay", pushinpay)
    yield estado
    _encerrar_esperas_pendentes()  # nada pendente para os outros testes


def _usar(canal: str = "email") -> dict:
    valores = {
        "credencial_banco": modelos_prontos.CREDENCIAL_EXEMPLO,
        "credencial_email": "smtp_regua",
        "credencial_whatsapp": "wa_regua",
        "credencial_pushinpay": "pp_regua",
    }
    return modelos_prontos.usar(f"regua-cobranca-{canal}", valores)


def _passar_dias(dias: int) -> dict:
    return jornadas.retomar_vencidas(datetime.now(UTC) + timedelta(days=dias, minutes=1))


def _status_da_cobranca(id_cobranca: int = 1) -> str:
    banco = sqlite3.connect(PASTA_DADOS / modelos_prontos.BANCO_EXEMPLO)
    try:
        return banco.execute(
            "SELECT status FROM cobrancas WHERE id = ?", (id_cobranca,)
        ).fetchone()[0]
    finally:
        banco.close()


def _assuntos(estado) -> list[str]:
    return [assunto for _, assunto, _ in estado["enviados"]]


def test_pagou_o_pix_e_a_cobranca_recebe_baixa(regua):
    fluxo = _usar()
    execucao = executar_workflow(fluxo, {}, "manual")
    assert execucao["status"] == "aguardando", execucao["erro"]
    assert _assuntos(regua) == [f"Sua fatura vence em {_data_br(2)}"]

    assert _passar_dias(3)["retomadas"] == 1  # chegou o vencimento
    assert regua["pix"] == ["criar_cobranca_pix"]
    pix = regua["enviados"][1]
    assert pix[1] == "Sua fatura vence hoje: PIX copia e cola" and "PIXCOPIAECOLA" in pix[2]
    assert "Carla" not in pix[2] and "Ana" in pix[2]  # cliente 1 do banco de exemplo

    regua["pago"] = True
    assert _passar_dias(6)["retomadas"] == 1
    assert regua["pix"] == ["criar_cobranca_pix", "consultar_transacao"]
    assert len(regua["enviados"]) == 2  # pagou: nada de aviso de atraso
    assert _status_da_cobranca() == "pago"


def test_nao_pagou_recebe_aviso_de_atraso_com_o_pix(regua):
    executar_workflow(_usar(), {}, "manual")
    _passar_dias(3)
    _passar_dias(6)
    atraso = regua["enviados"][-1]
    assert atraso[1] == f"Fatura em atraso desde {_data_br(2)}" and "PIXCOPIAECOLA" in atraso[2]
    assert _status_da_cobranca() == "aberto"


def test_baixa_manual_antes_do_vencimento_encerra_a_regua(regua):
    executar_workflow(_usar(), {}, "manual")
    banco = sqlite3.connect(PASTA_DADOS / modelos_prontos.BANCO_EXEMPLO)
    banco.execute("UPDATE cobrancas SET status = 'pago' WHERE id = 1")
    banco.commit()
    banco.close()
    _passar_dias(3)
    assert regua["pix"] == []  # nem gera PIX
    assert len(regua["enviados"]) == 1


def test_versao_whatsapp_usa_os_tres_templates(regua):
    executar_workflow(_usar("whatsapp"), {}, "manual")
    _passar_dias(3)
    _passar_dias(6)
    templates = [template for canal, template, _ in regua["enviados"] if canal == "whatsapp"]
    assert templates == ["regua_lembrete", "regua_pix", "regua_atraso"]
    variaveis_atraso = regua["enviados"][-1][2].split("\n")
    assert variaveis_atraso[-1] == "PIXCOPIAECOLA"
    modelo = modelos_prontos.MODELOS_POR_ID["regua-cobranca-whatsapp"]
    assert "regua_atraso" in modelo["whatsapp_template"]["corpo"]


def test_grafo_tem_o_desvio_pago_ou_nao():
    grafo = modelos_prontos.montar(
        "regua-cobranca-email",
        {
            "credencial_banco": "b",
            "credencial_email": "e",
            "credencial_pushinpay": "p",
            "tabela_cobrancas": "faturas",
            "coluna_status_cobranca": "situacao",
        },
    )
    nos = grafo["drawflow"]["Home"]["data"]
    pago = nos["10"]["outputs"]
    assert pago["output_1"]["connections"] == [{"node": "11", "input": "input_1"}]
    assert pago["output_2"]["connections"] == [{"node": "12", "input": "input_1"}]
    assert nos["11"]["data"]["config"]["sql"] == "UPDATE faturas SET situacao = ? WHERE id = ?"
    assert nos["11"]["inputs"]["input_1"]["connections"] == [{"node": "10", "input": "output_1"}]
    assert (
        nos["13"]["outputs"] == {}
        and nos["5"]["data"]["config"]["continuar_se_coluna"] == "situacao"
    )


def test_buscar_registro_so_continua_se_o_status_bate():
    modelos_prontos.criar_banco_exemplo()
    cred = db.obter_credencial(modelos_prontos.CREDENCIAL_EXEMPLO, mascarar_dados=False)["dados"]
    base = {"acao": "buscar_registro", "tabela": "cobrancas", "valor": 3}  # status 'pago'
    regra = {**base, "continuar_se_coluna": "status"}
    assert bancos.executar_banco({**regra, "continuar_se_valor": "aberto"}, cred)["fim"] is True
    assert "fim" not in bancos.executar_banco({**regra, "continuar_se_valor": "PAGO"}, cred)
    assert "fim" not in bancos.executar_banco(base, cred)  # sem regra: igual a antes


def _data_br(dias: int) -> str:
    from app.gatilhos import agora_local

    return (agora_local() + timedelta(days=dias)).strftime("%d/%m/%Y")
