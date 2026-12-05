"""Conectores de loja (C4) e conector/gatilho da Lagoa (C14)."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from app import db, lagoa, lojas
from app.connectors import CATALOGO_POR_TIPO, executar


class Resposta:
    def __init__(self, status=200, dados=None):
        self.status_code = status
        self._dados = dados if dados is not None else {}
        self.text = json.dumps(self._dados)

    def json(self):
        return self._dados


@pytest.fixture
def http_falso(monkeypatch):
    pedidos = []
    respostas: list[Resposta] = []

    class Cliente:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, method, url, **kwargs):
            pedidos.append({"metodo": method, "url": url, **kwargs})
            return respostas.pop(0) if respostas else Resposta(200, {"ok": True})

    monkeypatch.setattr(lojas.httpx, "Client", Cliente)
    monkeypatch.setattr(lagoa.httpx, "Client", Cliente)
    return pedidos, respostas


def _cred(nome, tipo, dados):
    if not db.obter_credencial(nome):
        db.criar_credencial(nome, tipo, dados)
    return nome


def test_todas_as_lojas_no_catalogo_com_acoes_e_logo():
    for tipo, loja in lojas.LOJAS.items():
        item = CATALOGO_POR_TIPO[tipo]
        assert item["conjunto"] == "Lojas" and item["logo"].endswith(f"loja-{tipo}.svg")
        assert item["campos"][0]["opcoes"] == list(loja["acoes"])


def test_nuvemshop_autentica_no_cabecalho_proprio_e_escapa_ids(http_falso):
    pedidos, _ = http_falso
    cred = _cred(
        "ns", "nuvemshop", {"access_token": "tk", "loja_id": "999", "email_contato": "a@b.com"}
    )
    executar("nuvemshop", {"acao": "obter_pedido", "credencial": cred, "id": "12/../../x"}, {})
    pedido = pedidos[-1]
    assert pedido["url"] == "https://api.nuvemshop.com.br/v1/999/orders/12%2F..%2F..%2Fx"
    assert pedido["headers"]["Authentication"] == "bearer tk"
    assert pedido["headers"]["User-Agent"] == "Capivara Cloud (a@b.com)"
    with pytest.raises(ValueError, match="ID do pedido"):
        executar("nuvemshop", {"acao": "obter_pedido", "credencial": cred}, {})


def test_mercado_pago_pix_com_idempotencia(http_falso):
    pedidos, respostas = http_falso
    respostas.append(Resposta(201, {"id": 123, "status": "pending"}))
    cred = _cred("mp", "mercado_pago", {"access_token": "APP_USR-1"})
    saida = executar(
        "mercado_pago",
        {
            "acao": "criar_pix",
            "credencial": cred,
            "valor": "19,90",
            "email": "ana@x.com",
            "descricao": "Pedido 7",
        },
        {},
    )
    assert saida["json"]["id"] == 123
    pedido = pedidos[-1]
    assert (
        pedido["json"]["transaction_amount"] == 19.9
        and pedido["json"]["payment_method_id"] == "pix"
    )
    assert (
        pedido["headers"]["Authorization"] == "Bearer APP_USR-1"
        and pedido["headers"]["X-Idempotency-Key"]
    )


def test_tiny_token_na_consulta_vtex_dois_cabecalhos_e_erro_legivel(http_falso):
    pedidos, respostas = http_falso
    executar(
        "tiny",
        {"acao": "obter_pedido", "credencial": _cred("tiny", "tiny", {"token": "T1"}), "id": "55"},
        {},
    )
    assert pedidos[-1]["params"] == {"formato": "json", "token": "T1"}
    assert pedidos[-1]["url"].endswith("/pedido.obter.php?id=55")
    cred = _cred("vtex", "vtex", {"conta": "loja", "app_key": "K", "app_token": "T"})
    executar("vtex", {"acao": "listar_pedidos", "credencial": cred}, {})
    assert pedidos[-1]["url"] == "https://loja.vtexcommercestable.com.br/api/oms/pvt/orders"
    assert pedidos[-1]["headers"]["X-VTEX-API-AppToken"] == "T"
    respostas.append(Resposta(401, {"message": "unauthorized"}))
    with pytest.raises(ValueError, match="VTEX respondeu HTTP 401"):
        executar("vtex", {"acao": "listar_pedidos", "credencial": cred}, {})


def test_brevo_monta_email(http_falso):
    pedidos, _ = http_falso
    cred = _cred(
        "brevo",
        "brevo",
        {"api_key": "xkeysib", "remetente": "loja@x.com", "remetente_nome": "Loja"},
    )
    executar(
        "brevo",
        {
            "acao": "enviar_email",
            "credencial": cred,
            "para": "ana@x.com",
            "assunto": "Oi",
            "html": "<p>Oi</p>",
        },
        {},
    )
    assert pedidos[-1]["headers"]["api-key"] == "xkeysib"
    assert pedidos[-1]["json"]["to"] == [{"email": "ana@x.com"}]


def test_lagoa_dispara_e_espera_job(http_falso):
    pedidos, respostas = http_falso
    cred = _cred("lagoa", "lagoa", {"url": "https://lagoa.empresa.com", "token": "capi_abc"})
    respostas.append(Resposta(201, {"job": {"id": 7, "status": "pendente"}}))
    saida = executar(
        "lagoa",
        {
            "acao": "disparar_job",
            "credencial": cred,
            "processo": "emitir_nf",
            "entrada": '{"pedido": 1}',
        },
        {},
    )
    assert saida == {"job_id": 7, "status": "pendente", "processo": "emitir_nf"}
    assert pedidos[-1]["json"] == {"processo": "emitir_nf", "entrada": {"pedido": 1}}
    assert pedidos[-1]["headers"]["Authorization"] == "Bearer capi_abc"
    respostas.extend(
        [
            Resposta(200, {"job": {"id": 7, "status": "executando"}}),
            Resposta(200, {"job": {"id": 7, "status": "concluido", "mensagem": "ok"}}),
        ]
    )
    saida = lagoa.executar_lagoa(
        {"acao": "esperar_job", "job_id": "7"},
        {"url": "https://lagoa.empresa.com", "token": "capi_abc"},
        dormir=lambda s: None,
    )
    assert saida["status"] == "concluido"
    respostas.append(Resposta(200, {"job": {"id": 7, "status": "falhou", "mensagem": "seletor"}}))
    with pytest.raises(ValueError, match="terminou como falhou"):
        lagoa.executar_lagoa(
            {"acao": "esperar_job", "job_id": "7"},
            {"url": "https://lagoa.empresa.com", "token": "capi_abc"},
            dormir=lambda s: None,
        )


def test_evento_da_lagoa_assinado_dispara_fluxo(grafo, cliente_anonimo):
    fluxo = db.criar_workflow(
        "Robô falhou",
        "",
        grafo(
            [
                (1, "gatilho_lagoa", {"segredo": "s3gr3d0", "eventos": "job_falhou"}),
                (
                    2,
                    "log",
                    {"mensagem": "{{ entrada.job.processo_nome }}: {{ entrada.job.mensagem }}"},
                ),
            ],
            [(1, 1, 2)],
        ),
    )
    corpo = json.dumps(
        {"evento": "job_falhou", "job": {"processo_nome": "emitir_nf", "mensagem": "seletor"}}
    ).encode()
    assinatura = "sha256=" + hmac.new(b"s3gr3d0", corpo, hashlib.sha256).hexdigest()
    url = f"/api/lagoa/eventos/{fluxo['id']}"
    assert (
        cliente_anonimo.post(
            url, content=corpo, headers={"X-Capivara-Assinatura": "sha256=x"}
        ).status_code
        == 401
    )
    resposta = cliente_anonimo.post(
        url, content=corpo, headers={"X-Capivara-Assinatura": assinatura}
    ).json()
    execucao = db.obter_execucao(resposta["execucao_id"])
    assert execucao["passos"][-1]["saida"]["mensagem"] == "emitir_nf: seletor"
    outro = json.dumps({"evento": "job_concluido"}).encode()
    assinatura = "sha256=" + hmac.new(b"s3gr3d0", outro, hashlib.sha256).hexdigest()
    assert (
        "ignorado"
        in cliente_anonimo.post(
            url, content=outro, headers={"X-Capivara-Assinatura": assinatura}
        ).json()
    )
