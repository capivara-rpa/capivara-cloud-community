"""Gatilho "Evento da loja" (assinaturas por plataforma) e conexão guiada (OAuth)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs, urlparse

import pytest

from app import db, lojas_gatilhos, oauth_lojas

SEGREDO = "segredo-do-app"


def _cred(nome, tipo, dados):
    if db.obter_credencial(nome):
        db.atualizar_dados_credencial(nome, dados)
    else:
        db.criar_credencial(nome, tipo, dados)
    return nome


def _fluxo(grafo, plataforma, credencial="", eventos="", ativo=True):
    return db.criar_workflow(
        f"Loja {plataforma}",
        "",
        grafo(
            [
                (
                    1,
                    "gatilho_loja",
                    {"plataforma": plataforma, "credencial": credencial, "eventos": eventos},
                ),
                (2, "log", {"mensagem": "{{ entrada.evento }} {{ entrada.id }}"}),
            ],
            [(1, 1, 2)],
        ),
        ativo,
    )


@pytest.fixture
def rodados(monkeypatch):
    lista = []
    monkeypatch.setattr(lojas_gatilhos, "_rodar_em_segundo_plano", lambda wf, ev: lista.append(ev))
    return lista


def _receber(fluxo, plataforma, corpo, cabecalhos=None, consulta=None, rodados=None):
    return lojas_gatilhos.receber(
        plataforma,
        fluxo["id"],
        lojas_gatilhos.chave_do_fluxo(fluxo["id"]),
        corpo,
        cabecalhos or {},
        consulta or {},
        rodar=lambda wf, ev: rodados.append(ev),
    )


def _hex(corpo: bytes, segredo: str = SEGREDO) -> str:
    return hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def _b64(corpo: bytes, segredo: str = SEGREDO) -> str:
    return base64.b64encode(hmac.new(segredo.encode(), corpo, hashlib.sha256).digest()).decode()


def test_nuvemshop_assinatura_filtro_e_repetida(grafo):
    rodados = []
    cred = _cred("ev-ns-loja", "nuvemshop", {"client_secret": SEGREDO})
    fluxo = _fluxo(grafo, "nuvemshop", cred, eventos="order/paid")
    corpo = json.dumps({"store_id": 1, "event": "order/paid", "id": 777}).encode()
    with pytest.raises(lojas_gatilhos.AvisoRecusado, match="não confere"):
        _receber(
            fluxo, "nuvemshop", corpo, {"x-linkedstore-hmac-sha256": "errado"}, rodados=rodados
        )
    ok = _receber(
        fluxo, "nuvemshop", corpo, {"X-Linkedstore-HMAC-SHA256": _hex(corpo)}, rodados=rodados
    )
    assert ok["evento"] == "order/paid" and rodados[0]["id"] == "777"
    again = _receber(
        fluxo, "nuvemshop", corpo, {"x-linkedstore-hmac-sha256": _hex(corpo)}, rodados=rodados
    )
    assert again["ignorado"] == "entrega repetida" and len(rodados) == 1
    outro = json.dumps({"store_id": 1, "event": "order/created", "id": 8}).encode()
    filtrado = _receber(
        fluxo, "nuvemshop", outro, {"x-linkedstore-hmac-sha256": _hex(outro)}, rodados=rodados
    )
    assert "fora do filtro" in filtrado["ignorado"]


def test_shopify_bling_e_melhor_envio(grafo):
    rodados = []
    shop = _fluxo(grafo, "shopify", _cred("ev-shop", "shopify", {"client_secret": SEGREDO}))
    corpo = json.dumps({"id": 55}).encode()
    _receber(
        shop,
        "shopify",
        corpo,
        {
            "X-Shopify-Hmac-SHA256": _b64(corpo),
            "X-Shopify-Topic": "orders/paid",
            "X-Shopify-Webhook-Id": "w-1",
        },
        rodados=rodados,
    )
    assert rodados[-1]["evento"] == "orders/paid" and rodados[-1]["entrega"] == "shopify:w-1"

    bling = _fluxo(grafo, "bling", _cred("ev-bling", "bling", {"client_secret": SEGREDO}))
    corpo = json.dumps({"eventId": "e1", "event": "order.created", "data": {"id": 9}}).encode()
    _receber(
        bling, "bling", corpo, {"X-Bling-Signature-256": "sha256=" + _hex(corpo)}, rodados=rodados
    )
    assert rodados[-1]["evento"] == "order.created" and rodados[-1]["id"] == "9"

    me = _fluxo(grafo, "melhor_envio", _cred("ev-me", "melhor_envio", {"client_secret": SEGREDO}))
    corpo = json.dumps({"event": "order.posted", "data": {"id": "abc"}}).encode()
    _receber(me, "melhor_envio", corpo, {"x-me-signature": _b64(corpo)}, rodados=rodados)
    corpo2 = json.dumps({"event": "order.delivered", "data": {"id": "abc"}}).encode()
    _receber(
        me, "melhor_envio", corpo2, {"x-me-signature": _hex(corpo2)}, rodados=rodados
    )  # hex também
    assert [r["evento"] for r in rodados[-2:]] == ["order.posted", "order.delivered"]


def test_mercado_pago_manifesto_oficial(grafo):
    rodados = []
    fluxo = _fluxo(
        grafo, "mercado_pago", _cred("ev-mp", "mercado_pago", {"segredo_webhook": "mp-secret"})
    )
    corpo = json.dumps(
        {"type": "payment", "action": "payment.updated", "data": {"id": "123456"}}
    ).encode()
    ts = "1704908010"
    manifesto = f"id:123456;request-id:req-1;ts:{ts};".encode()
    v1 = hmac.new(b"mp-secret", manifesto, hashlib.sha256).hexdigest()
    _receber(
        fluxo,
        "mercado_pago",
        corpo,
        {"x-signature": f"ts={ts},v1={v1}", "x-request-id": "req-1"},
        {"data.id": "123456", "type": "payment"},
        rodados=rodados,
    )
    assert rodados[-1]["evento"] == "payment.updated" and rodados[-1]["id"] == "123456"
    with pytest.raises(lojas_gatilhos.AvisoRecusado):
        _receber(
            fluxo,
            "mercado_pago",
            corpo,
            {"x-signature": f"ts={ts},v1={v1}", "x-request-id": "outro"},
            rodados=rodados,
        )


def test_sem_segredo_recusa_e_nao_assinadas_dependem_da_chave(grafo):
    rodados = []
    sem = _fluxo(grafo, "nuvemshop", _cred("ev-ns-sem", "nuvemshop", {"access_token": "x"}))
    with pytest.raises(lojas_gatilhos.AvisoRecusado, match="segredo"):
        _receber(sem, "nuvemshop", b"{}", rodados=rodados)

    vtex = _fluxo(grafo, "vtex")
    assert _receber(vtex, "vtex", b'{"hookConfig": "ping"}', rodados=rodados) == {
        "ok": True,
        "ping": True,
    }
    corpo = json.dumps(
        {"OrderId": "v-1", "State": "payment-approved", "LastChange": "2026"}
    ).encode()
    _receber(vtex, "vtex", corpo, rodados=rodados)
    assert rodados[-1]["evento"] == "payment-approved"
    with pytest.raises(lojas_gatilhos.AvisoRecusado, match="Endereço"):
        lojas_gatilhos.receber(
            "vtex", vtex["id"], "chave-errada", corpo, {}, {}, rodar=lambda *a: None
        )

    tiny = _fluxo(grafo, "tiny")
    corpo = json.dumps(
        {
            "evento": "atualizacao_situacao_pedido",
            "pedidos": [{"id": 789, "situacao_atual": "faturado"}],
        }
    ).encode()
    _receber(tiny, "tiny", corpo, rodados=rodados)
    assert rodados[-1]["id"] == "789"

    pausado = _fluxo(grafo, "tiny", ativo=False)
    assert _receber(pausado, "tiny", corpo, rodados=rodados)["ignorado"] == "fluxo pausado"


def test_rota_publica_e_url_do_fluxo(grafo, cliente, cliente_anonimo, monkeypatch):
    monkeypatch.setattr(lojas_gatilhos, "_rodar_em_segundo_plano", lambda wf, ev: None)
    fluxo = _fluxo(grafo, "tiny")
    info = cliente.get(f"/api/lojas/url/{fluxo['id']}?plataforma=tiny").json()
    assert info["url"].endswith(
        f"/api/lojas/eventos/tiny/{fluxo['id']}/{lojas_gatilhos.chave_do_fluxo(fluxo['id'])}"
    )
    assert info["assinada"] is False
    caminho = urlparse(info["url"]).path
    corpo = {"evento": "atualizacao_situacao_pedido", "pedidos": [{"id": 1}]}
    assert cliente_anonimo.post(caminho, json=corpo).json()["ok"] is True
    assert (
        cliente_anonimo.post(caminho.rsplit("/", 1)[0] + "/errada", json=corpo).status_code == 404
    )


class ClienteFalso:
    def __init__(self, resposta):
        self.resposta, self.pedidos = resposta, []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, **kwargs):
        self.pedidos.append({"url": url, **kwargs})
        dados = self.resposta

        class R:
            status_code = 200
            text = json.dumps(dados)

            def json(self):
                return dados

        return R()


def test_oauth_nuvemshop_completo():
    _cred("ev-ns-oauth", "nuvemshop", {"client_id": "4321", "client_secret": SEGREDO})
    url = oauth_lojas.iniciar("nuvemshop", "ev-ns-oauth")
    assert url.startswith("https://www.nuvemshop.com.br/apps/4321/authorize?state=")
    estado = parse_qs(urlparse(url).query)["state"][0]
    http = ClienteFalso({"access_token": "tok", "token_type": "bearer", "user_id": 99})
    assert oauth_lojas.concluir("nuvemshop", {"code": "c1", "state": estado}, http) == "ev-ns-oauth"
    assert http.pedidos[0]["json"]["grant_type"] == "authorization_code"
    dados = db.obter_credencial("ev-ns-oauth", mascarar_dados=False)["dados"]
    assert dados["access_token"] == "tok" and dados["loja_id"] == "99"
    with pytest.raises(ValueError, match="adulterado"):
        oauth_lojas.concluir("nuvemshop", {"code": "c", "state": estado[:-2] + "xx"}, http)
    with pytest.raises(ValueError, match="expirado|inválido"):
        oauth_lojas.concluir("shopify", {"code": "c", "state": estado}, http)


def test_oauth_shopify_confere_hmac_e_renova():
    _cred(
        "ev-shop-oauth",
        "shopify",
        {"client_id": "cid", "client_secret": SEGREDO, "loja": "minha-loja"},
    )
    url = oauth_lojas.iniciar("shopify", "ev-shop-oauth")
    assert url.startswith("https://minha-loja.myshopify.com/admin/oauth/authorize?")
    estado = parse_qs(urlparse(url).query)["state"][0]
    consulta = {"code": "c2", "shop": "minha-loja.myshopify.com", "state": estado, "timestamp": "1"}
    mensagem = "&".join(f"{k}={v}" for k, v in sorted(consulta.items()))
    consulta["hmac"] = hmac.new(SEGREDO.encode(), mensagem.encode(), hashlib.sha256).hexdigest()
    with pytest.raises(ValueError, match="não confere"):
        oauth_lojas.concluir("shopify", {**consulta, "hmac": "0" * 64}, ClienteFalso({}))
    http = ClienteFalso({"access_token": "a1", "refresh_token": "r1", "expires_in": 60})
    oauth_lojas.concluir("shopify", consulta, http)
    assert http.pedidos[0]["data"]["expiring"] == "1"
    dados = db.obter_credencial("ev-shop-oauth", mascarar_dados=False)["dados"]
    assert dados["expira_em"] - time.time() < 120
    novo = ClienteFalso({"access_token": "a2", "refresh_token": "r2", "expires_in": 3600})
    renovado = oauth_lojas.renovar_se_preciso("ev-shop-oauth", "shopify", dados, novo)
    assert (
        renovado["access_token"] == "a2"
        and novo.pedidos[0]["data"]["grant_type"] == "refresh_token"
    )
    assert (
        oauth_lojas.renovar_se_preciso("ev-shop-oauth", "shopify", renovado, ClienteFalso({}))
        is renovado
    )


def test_oauth_bling_usa_basic_auth():
    _cred("ev-bling-oauth", "bling", {"client_id": "bid", "client_secret": "bsec"})
    estado = parse_qs(urlparse(oauth_lojas.iniciar("bling", "ev-bling-oauth")).query)["state"][0]
    http = ClienteFalso({"access_token": "bt", "refresh_token": "br", "expires_in": 21600})
    oauth_lojas.concluir("bling", {"code": "c3", "state": estado}, http)
    pedido = http.pedidos[0]
    assert pedido["headers"]["Authorization"] == "Basic " + base64.b64encode(b"bid:bsec").decode()
    assert "client_secret" not in pedido["data"]  # o Bling não aceita credenciais no corpo
