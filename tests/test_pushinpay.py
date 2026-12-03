"""Conector PushinPay — sem rede."""

from __future__ import annotations

import json

import pytest

from app import pushinpay
from app.connectors import CATALOGO_POR_TIPO, executar

URL = pushinpay.URL_PRODUCAO
ID = "9c29870c-9f69-4bb6-90d3-2dce9453bb45"


class Resposta:
    def __init__(self, dados=None, status=200, conteudo=None, tipo="application/json"):
        self.dados = {} if dados is None else dados
        self.status_code = status
        self.text = json.dumps(self.dados) if conteudo is None else ""
        self.content = conteudo if conteudo is not None else self.text.encode()
        self.headers = {"content-type": tipo}

    def json(self):
        return self.dados


@pytest.fixture
def pp(monkeypatch):
    estado = {"cred": {"token": "tok"}, "respostas": [], "chamadas": []}
    monkeypatch.setattr(
        pushinpay, "obter_credencial", lambda nome, mascarar_dados=False: {"dados": estado["cred"]}
    )

    def request(metodo, url, **kwargs):
        estado["chamadas"].append({"metodo": metodo, "url": url, **kwargs})
        return estado["respostas"].pop(0)

    monkeypatch.setattr(pushinpay.httpx, "request", request)
    pushinpay._ULTIMAS_CONSULTAS.clear()
    return estado


def _rodar(config):
    return executar("pushinpay", {"credencial": "pix", **config}, {})


def test_no_catalogo():
    item = CATALOGO_POR_TIPO["pushinpay"]
    assert item["conjunto"] == "Pagamentos" and item["credencial_tipo"] == "pushinpay"
    acoes = next(c for c in item["campos"] if c["nome"] == "acao")["opcoes"]
    assert {"criar_cobranca_pix", "consultar_transacao", "sacar_pix", "criar_assinatura"} <= set(
        acoes
    )


def test_criar_cobranca_em_reais_com_split(pp):
    pp["respostas"] = [
        Resposta({"id": ID, "status": "created", "value": 2590, "qr_code": "000201"})
    ]
    saida = _rodar(
        {
            "acao": "criar_cobranca_pix",
            "valor": "25,90",
            "descricao": "Pedido 1",
            "split": '[{"conta": "c1", "valor": 5}]',
        }
    )
    chamada = pp["chamadas"][0]
    assert chamada["url"] == f"{URL}/api/pix/cashIn"
    assert chamada["headers"]["Authorization"] == "Bearer tok"
    assert chamada["headers"]["Content-Type"] == "application/json"
    assert chamada["json"] == {
        "value": 2590,
        "description": "Pedido 1",
        "split_rules": [{"value": 500, "account_id": "c1"}],
    }
    assert saida["json"]["valor_reais"] == 25.9


def test_validacoes_de_valor(pp):
    with pytest.raises(ValueError, match="R\\$ 0,50"):
        _rodar({"acao": "criar_cobranca_pix", "valor": "0,49"})
    with pytest.raises(ValueError, match="soma do split"):
        _rodar({"acao": "criar_cobranca_pix", "valor": 10, "split": [{"conta": "c", "valor": 11}]})
    with pytest.raises(ValueError, match="R\\$ 1,00"):
        _rodar({"acao": "sacar_pix", "valor": "0,99", "chave_pix": "x"})
    with pytest.raises(ValueError, match="valor"):
        _rodar({"acao": "criar_cobranca_pix"})
    assert pp["chamadas"] == []


def test_consulta_limitada_a_uma_por_minuto(pp):
    pp["respostas"] = [Resposta({"id": ID, "status": "paid", "value": 1000})]
    saida = _rodar({"acao": "consultar_transacao", "id": ID})
    assert saida["pago"] is True and saida["json"]["valor_reais"] == 10.0
    with pytest.raises(ValueError, match="1x por minuto"):
        _rodar({"acao": "consultar_transacao", "id": ID})
    assert len(pp["chamadas"]) == 1


def test_saque_saldo_e_reembolso(pp):
    pp["respostas"] = [
        Resposta({"id": "s1", "status": "created", "value": 5000}),
        Resposta({"amount": 65439, "blocked_balance": "3634"}),
        Resposta({"id": ID, "status": "canceled"}),
    ]
    _rodar(
        {
            "acao": "sacar_pix",
            "valor": 50,
            "chave_pix": "12345678909",
            "cpf_cnpj_recebedor": "123.456.789-09",
        }
    )
    saldo = _rodar({"acao": "consultar_saldo"})
    _rodar({"acao": "reembolsar", "id": ID})
    saque = pp["chamadas"][0]["json"]
    assert saque == {
        "value": 5000,
        "pix_key": "12345678909",
        "pix_key_type": "national_registration",
        "receiver_national_registration": "12345678909",
    }
    assert saldo["json"]["disponivel_reais"] == 654.39
    assert pp["chamadas"][2]["url"] == f"{URL}/api/transactions/{ID}/refund"


def test_assinatura(pp):
    pp["respostas"] = [Resposta({"id": "a1"}), Resposta({})]
    _rodar(
        {
            "acao": "criar_assinatura",
            "valor": "29,90",
            "valor_promocional": "9,90",
            "frequencia": "anual",
            "novas_tentativas": False,
            "webhook_url": "https://cloud.exemplo.com/webhook/x",
            "split": '[{"conta": "c1", "valor": 1, "escopo": "primeira"}]',
        }
    )
    corpo = pp["chamadas"][0]["json"]
    assert corpo["value"] == 2990 and corpo["promo_value"] == 990 and corpo["frequency"] == 4
    assert corpo["pix_recurring_retry_policy"] == 1
    assert corpo["split_rules"][0]["recurrence_scope"] == "first_paid_occurrence"
    _rodar({"acao": "cancelar_assinatura", "id": "a1"})
    assert pp["chamadas"][1]["metodo"] == "DELETE"
    with pytest.raises(ValueError, match="webhook_url"):
        _rodar({"acao": "criar_assinatura", "valor": 10})


def test_boleto_conta_infracoes_e_sandbox(pp):
    pp["cred"] = {"token": "tok", "sandbox": True}
    pp["respostas"] = [
        Resposta({"id": "b1"}),
        Resposta(conteudo=b"%PDF", tipo="application/pdf"),
        Resposta({"name": "Fulano"}),
        Resposta([]),
    ]
    _rodar({"acao": "criar_boleto", "dados": {"value": 1000}})
    pdf = _rodar({"acao": "requisicao", "caminho": f"/api/transactions/{ID}/boleto/pdf"})
    _rodar({"acao": "obter_conta", "id": "c1"})
    _rodar({"acao": "listar_infracoes"})
    urls = [c["url"] for c in pp["chamadas"]]
    assert urls[0] == f"{pushinpay.URL_SANDBOX}/api/transactions/bankslip"
    assert pdf["json"] is None and pdf["tamanho"] == 4
    assert pp["chamadas"][2]["params"] == {"id": "c1"}
    for caminho in ("https://outro.com/api/x", "/api/../x", "/balance"):
        with pytest.raises(ValueError, match="/api/"):
            _rodar({"acao": "requisicao", "caminho": caminho})


def test_erro_e_ler_webhook(pp):
    pp["respostas"] = [Resposta({"message": "IP não configurado"}, 401)]
    with pytest.raises(ValueError, match="HTTP 401 — IP não configurado"):
        _rodar({"acao": "consultar_saldo"})
    aviso = _rodar({"acao": "ler_webhook", "dados": {"id": ID, "status": "paid", "value": 1500}})
    assert aviso["resultado"]["pago"] and aviso["resultado"]["valor_reais"] == 15.0
    with pytest.raises(ValueError, match="sem id"):
        _rodar({"acao": "ler_webhook", "dados": {}})
    pp["cred"] = {}
    with pytest.raises(ValueError, match="token"):
        _rodar({"acao": "consultar_saldo"})
