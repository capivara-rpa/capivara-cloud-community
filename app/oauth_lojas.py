"""Conexão guiada (OAuth 2.0, authorization code) com as lojas: o cliente clica em "Conectar",
autoriza na loja e o token vai sozinho para a credencial.

A credencial guarda os dados do app cadastrado na plataforma (``client_id`` e
``client_secret``; na Shopify também ``loja``) e recebe ``access_token``, ``refresh_token`` e
``expira_em``. Tokens com validade são renovados antes de cada uso (``renovar_se_preciso``).

Endereço de retorno para cadastrar no app da plataforma:
``<CAPIVARA_CLOUD_URL_PUBLICA>/api/oauth/<plataforma>/retorno``.

Endpoints conforme as documentações oficiais (dez/2026). Bling e Melhor Envio: a página
oficial não deixou ler os endereços exatos de autorização/token; usamos os publicados nos
exemplos da API v3 do Bling e no padrão OAuth do Melhor Envio — **confirme no primeiro teste**.
Mercado Livre e Tiny (API v2) seguem com token manual.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from . import db

PROVEDORES: dict[str, dict[str, Any]] = {
    "nuvemshop": {
        "autorizar": "https://www.nuvemshop.com.br/apps/{client_id}/authorize",
        "token": "https://www.nuvemshop.com.br/apps/authorize/token",
        "envio": "json",
    },
    "shopify": {
        "autorizar": "https://{loja}.myshopify.com/admin/oauth/authorize",
        "token": "https://{loja}.myshopify.com/admin/oauth/access_token",
        "envio": "form",
        "escopo": (
            "read_orders,write_orders,read_products,write_products,read_customers,"
            "read_inventory,write_inventory"
        ),
    },
    "mercado_pago": {
        "autorizar": "https://auth.mercadopago.com/authorization",
        "token": "https://api.mercadopago.com/oauth/token",
        "envio": "json",
    },
    "bling": {
        "autorizar": "https://www.bling.com.br/Api/v3/oauth/authorize",
        "token": "https://www.bling.com.br/Api/v3/oauth/token",
        "envio": "basic",
    },
    "melhor_envio": {
        "autorizar": "https://{servidor}/oauth/authorize",
        "token": "https://{servidor}/oauth/token",
        "envio": "form",
        "escopo": "cart-read cart-write orders-read shipping-calculate shipping-checkout "
        "shipping-generate shipping-print shipping-tracking ecommerce-shipping",
    },
}
_LOJA_SHOPIFY = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9\-]*$")
_VALIDADE_ESTADO = 15 * 60


def _segredo() -> bytes:
    from .security import _chave

    return hashlib.sha256(b"capivara-oauth:" + _chave()).digest()


def url_retorno(plataforma: str) -> str:
    from .marketing import url_publica

    return f"{url_publica()}/api/oauth/{plataforma}/retorno"


def _estado(plataforma: str, credencial: str) -> str:
    dados = json.dumps(
        {
            "p": plataforma,
            "c": credencial,
            "n": secrets.token_hex(8),
            "e": int(time.time()) + _VALIDADE_ESTADO,
        },
        separators=(",", ":"),
    )
    corpo = base64.urlsafe_b64encode(dados.encode()).decode().rstrip("=")
    assinatura = hmac.new(_segredo(), corpo.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{corpo}.{assinatura}"


def _ler_estado(estado: str, plataforma: str) -> str:
    try:
        corpo, assinatura = estado.split(".", 1)
    except ValueError as exc:
        raise ValueError("Retorno inválido (state).") from exc
    esperado = hmac.new(_segredo(), corpo.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(assinatura, esperado):
        raise ValueError("Retorno inválido (state adulterado).")
    dados = json.loads(base64.urlsafe_b64decode(corpo + "=" * (-len(corpo) % 4)))
    if dados.get("p") != plataforma or dados.get("e", 0) < time.time():
        raise ValueError("Link de conexão expirado. Clique em Conectar de novo.")
    return str(dados["c"])


def _dados(credencial: str) -> dict[str, Any]:
    registro = db.obter_credencial(credencial, mascarar_dados=False)
    if not registro:
        raise ValueError(f"Credencial '{credencial}' não encontrada.")
    return dict(registro.get("dados") or {})


def _valores(plataforma: str, dados: dict[str, Any]) -> dict[str, str]:
    valores = {
        "client_id": str(dados.get("client_id") or ""),
        "loja": str(dados.get("loja") or ""),
        "servidor": "sandbox.melhorenvio.com.br"
        if str(dados.get("ambiente")) == "sandbox"
        else "melhorenvio.com.br",
    }
    if not valores["client_id"] or not dados.get("client_secret"):
        raise ValueError("Preencha client_id e client_secret do app na credencial.")
    if plataforma == "shopify" and not _LOJA_SHOPIFY.match(valores["loja"]):
        raise ValueError(
            "Na credencial da Shopify, informe 'loja' (o nome antes de .myshopify.com)."
        )
    return valores


def iniciar(plataforma: str, credencial: str) -> str:
    """Endereço da tela de autorização da loja."""
    if plataforma not in PROVEDORES:
        raise ValueError("Esta plataforma ainda não tem conexão guiada; use o token manual.")
    provedor, dados = PROVEDORES[plataforma], _dados(credencial)
    valores = _valores(plataforma, dados)
    estado = _estado(plataforma, credencial)
    base = provedor["autorizar"].format(**valores)
    if plataforma == "nuvemshop":
        return f"{base}?{urlencode({'state': estado})}"
    parametros = {
        "client_id": valores["client_id"],
        "redirect_uri": url_retorno(plataforma),
        "response_type": "code",
        "state": estado,
    }
    if plataforma == "shopify":
        parametros = {
            "client_id": valores["client_id"],
            "scope": provedor["escopo"],
            "redirect_uri": url_retorno(plataforma),
            "state": estado,
        }
    if plataforma == "mercado_pago":
        parametros["platform_id"] = "mp"
    if plataforma == "melhor_envio":
        parametros["scope"] = provedor["escopo"]
    if plataforma == "bling":
        parametros.pop("redirect_uri")  # o Bling usa a URL cadastrada no app
    return f"{base}?{urlencode(parametros)}"


def _hmac_shopify_ok(consulta: dict[str, str], segredo: str) -> bool:
    recebido = consulta.get("hmac", "")
    mensagem = "&".join(f"{k}={v}" for k, v in sorted(consulta.items()) if k != "hmac")
    esperado = hmac.new(segredo.encode(), mensagem.encode(), hashlib.sha256).hexdigest()
    return bool(recebido) and hmac.compare_digest(recebido, esperado)


def _pedir_token(
    plataforma: str, dados: dict[str, Any], corpo: dict[str, str], cliente: httpx.Client
) -> dict[str, Any]:
    provedor = PROVEDORES[plataforma]
    url = provedor["token"].format(**_valores(plataforma, dados))
    cabecalhos = {"Accept": "application/json", "User-Agent": "Capivara Cloud"}
    if provedor["envio"] == "basic":
        par = f"{dados['client_id']}:{dados['client_secret']}".encode()
        cabecalhos["Authorization"] = "Basic " + base64.b64encode(par).decode()
        resposta = cliente.post(url, data=corpo, headers=cabecalhos)
    else:
        corpo = {
            "client_id": str(dados["client_id"]),
            "client_secret": str(dados["client_secret"]),
            **corpo,
        }
        if provedor["envio"] == "json":
            resposta = cliente.post(url, json=corpo, headers=cabecalhos)
        else:
            resposta = cliente.post(url, data=corpo, headers=cabecalhos)
    try:
        retorno = resposta.json()
    except ValueError:
        retorno = {}
    if resposta.status_code >= 400 or not retorno.get("access_token"):
        detalhe = (
            retorno.get("error_description")
            or retorno.get("message")
            or retorno.get("error")
            or resposta.text[:200]
        )
        raise ValueError(f"A loja recusou o token (HTTP {resposta.status_code}): {detalhe}")
    return retorno


def _guardar(
    credencial: str, plataforma: str, dados: dict[str, Any], retorno: dict[str, Any]
) -> dict[str, Any]:
    dados = {**dados, "access_token": retorno["access_token"], "conectado_em": int(time.time())}
    if retorno.get("refresh_token"):
        dados["refresh_token"] = retorno["refresh_token"]
    if retorno.get("expires_in"):
        dados["expira_em"] = int(time.time()) + int(retorno["expires_in"])
    if plataforma == "nuvemshop":
        dados["loja_id"] = str(
            retorno.get("user_id") or retorno.get("store_id") or dados.get("loja_id") or ""
        )
    if plataforma == "melhor_envio":
        dados["token"] = retorno["access_token"]
    if plataforma == "mercado_pago" and retorno.get("user_id"):
        dados["usuario_id"] = str(retorno["user_id"])
    db.atualizar_dados_credencial(credencial, dados)
    return dados


def concluir(plataforma: str, consulta: dict[str, str], cliente: httpx.Client | None = None) -> str:
    """Troca o código pelo token e grava na credencial. Devolve o nome da credencial."""
    if plataforma not in PROVEDORES:
        raise ValueError("Plataforma sem conexão guiada.")
    if consulta.get("error"):
        raise ValueError(
            f"A loja não autorizou: {consulta.get('error_description') or consulta['error']}"
        )
    credencial = _ler_estado(str(consulta.get("state") or ""), plataforma)
    dados = _dados(credencial)
    codigo = str(consulta.get("code") or "")
    if not codigo:
        raise ValueError("A loja não devolveu o código de autorização.")
    if plataforma == "shopify":
        loja = str(consulta.get("shop") or "")
        if loja != f"{dados.get('loja')}.myshopify.com" or not _hmac_shopify_ok(
            consulta, str(dados["client_secret"])
        ):
            raise ValueError("Retorno da Shopify não confere (loja ou hmac).")
    corpo = {"code": codigo, "grant_type": "authorization_code"}
    if plataforma in {"mercado_pago", "melhor_envio"}:
        corpo["redirect_uri"] = url_retorno(plataforma)
    if plataforma == "shopify":
        corpo = {"code": codigo, "expiring": "1"}
    with cliente or httpx.Client(timeout=30) as http:
        retorno = _pedir_token(plataforma, dados, corpo, http)
    _guardar(credencial, plataforma, dados, retorno)
    return credencial


def renovar_se_preciso(
    credencial: str, plataforma: str, dados: dict[str, Any], cliente: httpx.Client | None = None
) -> dict[str, Any]:
    """Renova o access_token que vence em menos de 5 minutos (se houver refresh_token)."""
    expira = int(dados.get("expira_em") or 0)
    if plataforma not in PROVEDORES or not expira or not dados.get("refresh_token"):
        return dados
    if expira - time.time() > 300:
        return dados
    corpo = {"grant_type": "refresh_token", "refresh_token": str(dados["refresh_token"])}
    with cliente or httpx.Client(timeout=30) as http:
        retorno = _pedir_token(plataforma, dados, corpo, http)
    return _guardar(credencial, plataforma, dados, retorno)
