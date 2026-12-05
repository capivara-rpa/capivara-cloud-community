"""Gatilho "Evento da loja": a loja avisa o Cloud (pedido criado, pago, enviado...) e o fluxo roda.

Endereço de cada fluxo: ``/api/lojas/eventos/<plataforma>/<id do fluxo>/<chave>``. A chave é
derivada da chave do cofre do Cloud (não dá para adivinhar) e protege plataformas que não
assinam o aviso (Tiny, VTEX, Mercado Livre). Nas que assinam, a assinatura é conferida
**sempre** — sem o segredo na credencial, o aviso é recusado.

Assinaturas conforme a documentação oficial de cada plataforma (dez/2026):

- **Nuvemshop**: ``x-linkedstore-hmac-sha256`` = hex(HMAC-SHA256(corpo, client_secret)).
- **Shopify**: ``X-Shopify-Hmac-SHA256`` = base64(HMAC-SHA256(corpo, client_secret)); tópico em
  ``X-Shopify-Topic``; id da entrega em ``X-Shopify-Webhook-Id``.
- **Bling**: ``X-Bling-Signature-256`` = ``sha256=`` + hex(HMAC(corpo, client_secret)).
- **Melhor Envio**: ``X-ME-Signature`` = HMAC-SHA256(corpo, client_secret) — a doc não diz a
  codificação; o exemplo parece base64, então aceitamos base64 ou hex.
- **Mercado Pago**: ``x-signature: ts=...,v1=...``; v1 = hex(HMAC-SHA256(
  ``id:<data.id>;request-id:<x-request-id>;ts:<ts>;``, assinatura secreta do webhook)).
- **VTEX** (order hook): sem assinatura; responde ao ``{"hookConfig": "ping"}`` com 200.
- **Tiny** e **Mercado Livre**: sem assinatura documentada — só a chave do endereço.

As lojas esperam resposta em 3–5 s: o Cloud responde na hora e roda o fluxo em segundo plano.
Entregas repetidas (as lojas reenviam) são descartadas pelo id da entrega.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import threading
from typing import Any
from urllib.parse import parse_qs

import httpx

from . import db

logger = logging.getLogger("capivara.lojas")

PLATAFORMAS = {
    "nuvemshop": "Nuvemshop",
    "shopify": "Shopify",
    "mercado_pago": "Mercado Pago",
    "bling": "Bling",
    "melhor_envio": "Melhor Envio",
    "vtex": "VTEX",
    "tiny": "Tiny ERP",
    "mercado_livre": "Mercado Livre",
}
ASSINADAS = {"nuvemshop", "shopify", "mercado_pago", "bling", "melhor_envio"}
EVENTOS_SUGERIDOS = {
    "nuvemshop": "order/created, order/paid, order/fulfilled, order/cancelled",
    "shopify": "orders/create, orders/paid, orders/fulfilled, orders/cancelled",
    "mercado_pago": "payment.created, payment.updated",
    "bling": "order.created, order.updated",
    "melhor_envio": "order.posted, order.delivered, order.cancelled",
    "vtex": "payment-approved, invoiced, canceled",
    "tiny": "atualizacao_situacao_pedido",
    "mercado_livre": "orders_v2",
}


class AvisoRecusado(Exception):
    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status


def chave_do_fluxo(workflow_id: str) -> str:
    from .marketing import assinar

    return assinar("loja", workflow_id)[:24]


def url_do_fluxo(workflow_id: str, plataforma: str) -> str:
    from .marketing import url_publica

    chave = chave_do_fluxo(workflow_id)
    return f"{url_publica()}/api/lojas/eventos/{plataforma}/{workflow_id}/{chave}"


def _hmac(segredo: str, mensagem: bytes) -> bytes:
    return hmac.new(segredo.encode(), mensagem, hashlib.sha256).digest()


def _igual(a: str, b: str) -> bool:
    return hmac.compare_digest(a.strip(), b.strip())


def _segredo(cred: dict[str, Any], *nomes: str) -> str:
    for nome in nomes:
        if cred.get(nome):
            return str(cred[nome])
    return ""


def verificar_assinatura(
    plataforma: str,
    corpo: bytes,
    cabecalhos: dict[str, str],
    consulta: dict[str, str],
    cred: dict[str, Any],
) -> None:
    """Confere a assinatura do aviso; ``AvisoRecusado`` se faltar ou não bater."""
    if plataforma not in ASSINADAS:
        return
    h = {k.lower(): v for k, v in cabecalhos.items()}
    if plataforma == "mercado_pago":
        segredo = _segredo(cred, "segredo_webhook", "webhook_secret")
    else:
        segredo = _segredo(cred, "client_secret", "segredo_app", "app_secret")
    if not segredo:
        raise AvisoRecusado(
            401, f"Configure o segredo do webhook na credencial de {PLATAFORMAS[plataforma]}."
        )
    if plataforma == "nuvemshop":
        ok = _igual(h.get("x-linkedstore-hmac-sha256", ""), _hmac(segredo, corpo).hex())
    elif plataforma == "shopify":
        ok = _igual(
            h.get("x-shopify-hmac-sha256", ""), base64.b64encode(_hmac(segredo, corpo)).decode()
        )
    elif plataforma == "bling":
        ok = _igual(h.get("x-bling-signature-256", ""), "sha256=" + _hmac(segredo, corpo).hex())
    elif plataforma == "melhor_envio":
        recebido = h.get("x-me-signature", "")
        digest = _hmac(segredo, corpo)
        ok = _igual(recebido, base64.b64encode(digest).decode()) or _igual(recebido, digest.hex())
    else:  # mercado_pago
        partes = dict(
            item.split("=", 1) for item in h.get("x-signature", "").split(",") if "=" in item
        )
        partes = {k.strip(): v.strip() for k, v in partes.items()}
        dados = _json(corpo).get("data") or {}
        id_dado = str(consulta.get("data.id") or dados.get("id") or "")
        if id_dado and not id_dado.isdigit():
            id_dado = id_dado.lower()
        manifesto = ""
        if id_dado:
            manifesto += f"id:{id_dado};"
        if h.get("x-request-id"):
            manifesto += f"request-id:{h['x-request-id']};"
        if partes.get("ts"):
            manifesto += f"ts:{partes['ts']};"
        ok = bool(partes.get("v1")) and _igual(
            partes["v1"], _hmac(segredo, manifesto.encode()).hex()
        )
    if not ok:
        raise AvisoRecusado(401, "Assinatura do aviso não confere.")


def _json(corpo: bytes) -> dict[str, Any]:
    try:
        dados = json.loads(corpo or b"{}")
    except ValueError:
        return {}
    return dados if isinstance(dados, dict) else {}


def normalizar(
    plataforma: str, corpo: bytes, cabecalhos: dict[str, str], consulta: dict[str, str]
) -> dict[str, Any]:
    """``{plataforma, evento, id, entrega, dados}`` no mesmo formato para todas as lojas."""
    h = {k.lower(): v for k, v in cabecalhos.items()}
    dados = _json(corpo)
    evento, recurso, entrega = "", "", ""
    if plataforma == "nuvemshop":
        evento, recurso = dados.get("event", ""), dados.get("id", "")
    elif plataforma == "shopify":
        evento, recurso = h.get("x-shopify-topic", ""), dados.get("id", "")
        entrega = h.get("x-shopify-webhook-id", "")
    elif plataforma == "mercado_pago":
        evento = dados.get("action") or dados.get("type") or consulta.get("type", "")
        recurso = (dados.get("data") or {}).get("id") or consulta.get("data.id", "")
        entrega = h.get("x-request-id", "")
    elif plataforma == "bling":
        evento, recurso = dados.get("event", ""), (dados.get("data") or {}).get("id", "")
        entrega = str(dados.get("eventId") or "")
    elif plataforma == "melhor_envio":
        evento, recurso = dados.get("event", ""), (dados.get("data") or {}).get("id", "")
    elif plataforma == "vtex":
        evento, recurso = dados.get("State", ""), dados.get("OrderId", "")
        entrega = f"{recurso}:{evento}:{dados.get('LastChange', '')}"
    elif plataforma == "tiny":
        evento = dados.get("evento") or dados.get("tipo") or ""
        pedidos = dados.get("pedidos") or []
        recurso = (
            (pedidos[0] or {}).get("id", "")
            if pedidos
            else (dados.get("dados") or {}).get("id", "")
        )
    elif plataforma == "mercado_livre":
        evento, recurso = (
            dados.get("topic", ""),
            str(dados.get("resource", "")).rstrip("/").split("/")[-1],
        )
        entrega = str(dados.get("_id") or "")
    if not entrega:
        entrega = hashlib.sha256(corpo).hexdigest()[:32]
    return {
        "plataforma": plataforma,
        "evento": str(evento),
        "id": str(recurso),
        "entrega": f"{plataforma}:{entrega}",
        "dados": dados,
    }


def _ja_recebido(workflow_id: str, entrega: str) -> bool:
    with db.conectar() as conn:
        novo = conn.execute(
            "INSERT OR IGNORE INTO eventos_loja (entrega, workflow_id, recebido_em) "
            "VALUES (?, ?, ?)",
            (entrega, workflow_id, db.agora()),
        ).rowcount
    return not novo


def _rodar_em_segundo_plano(workflow: dict[str, Any], entrada: dict[str, Any]) -> None:
    from .engine import executar_workflow

    def tarefa() -> None:
        try:
            executar_workflow(workflow, entrada, gatilho=f"loja:{entrada['plataforma']}")
        except Exception:  # noqa: BLE001 - erro fica no log; a loja já recebeu o 200
            logger.exception("[lojas] fluxo %s falhou ao receber evento", workflow["id"])

    threading.Thread(target=tarefa, name="evento-loja", daemon=True).start()


def receber(
    plataforma: str,
    workflow_id: str,
    chave: str,
    corpo: bytes,
    cabecalhos: dict[str, str],
    consulta: dict[str, str],
    rodar: Any = _rodar_em_segundo_plano,
) -> dict[str, Any]:
    from .engine import _parsear

    if plataforma not in PLATAFORMAS:
        raise AvisoRecusado(404, "Plataforma desconhecida.")
    if not hmac.compare_digest(chave, chave_do_fluxo(workflow_id)):
        raise AvisoRecusado(404, "Endereço inválido.")
    workflow = db.obter_workflow(workflow_id)
    nos = _parsear(workflow["grafo"])[0] if workflow else {}
    gatilho = next(
        (
            n
            for n in nos.values()
            if n["tipo"] == "gatilho_loja"
            and (n["config"].get("plataforma") or plataforma) == plataforma
        ),
        None,
    )
    if not workflow or not gatilho:
        raise AvisoRecusado(404, "Fluxo sem gatilho 'Evento da loja' para esta plataforma.")
    if plataforma == "vtex" and _json(corpo).get("hookConfig") == "ping":
        return {"ok": True, "ping": True}
    nome_cred = str(gatilho["config"].get("credencial") or "")
    cred = (
        (db.obter_credencial(nome_cred, mascarar_dados=False) or {}).get("dados") or {}
        if nome_cred
        else {}
    )
    verificar_assinatura(plataforma, corpo, cabecalhos, consulta, cred)
    evento = normalizar(plataforma, corpo, cabecalhos, consulta)
    if not workflow["ativo"]:
        return {"ok": True, "ignorado": "fluxo pausado"}
    filtro = {
        e.strip().lower()
        for e in str(gatilho["config"].get("eventos") or "").split(",")
        if e.strip()
    }
    if filtro and evento["evento"].lower() not in filtro:
        return {"ok": True, "ignorado": f"evento {evento['evento']} fora do filtro"}
    if _ja_recebido(workflow_id, evento["entrega"]):
        return {"ok": True, "ignorado": "entrega repetida"}
    rodar(workflow, evento)
    return {"ok": True, "evento": evento["evento"], "id": evento["id"]}


def consulta_simples(query: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(query or "").items()}


# ------------------------------------------------------------------- cadastrar o webhook na loja


def registrar_na_loja(workflow_id: str) -> dict[str, Any]:
    """Cria a assinatura do webhook pela API (Nuvemshop, Shopify e VTEX)."""
    from .engine import _parsear
    from .lojas import LOJAS

    workflow = db.obter_workflow(workflow_id)
    nos = _parsear(workflow["grafo"])[0] if workflow else {}
    gatilho = next((n for n in nos.values() if n["tipo"] == "gatilho_loja"), None)
    if not gatilho:
        raise ValueError("O fluxo não tem o gatilho 'Evento da loja'.")
    plataforma = str(gatilho["config"].get("plataforma") or "")
    cred = (
        db.obter_credencial(str(gatilho["config"].get("credencial") or ""), mascarar_dados=False)
        or {}
    ).get("dados") or {}
    if not cred.get("access_token") and plataforma != "vtex":
        raise ValueError(
            "Conecte a loja (credencial com access_token) antes de registrar o webhook."
        )
    eventos = [
        e.strip()
        for e in str(
            gatilho["config"].get("eventos") or EVENTOS_SUGERIDOS.get(plataforma, "")
        ).split(",")
        if e.strip()
    ]
    url = url_do_fluxo(workflow_id, plataforma)
    criados = []
    with httpx.Client(timeout=20) as cliente:
        if plataforma == "nuvemshop":
            base = f"https://api.nuvemshop.com.br/v1/{cred.get('loja_id') or cred.get('user_id')}"
            cab = {
                "Authentication": f"bearer {cred['access_token']}",
                "User-Agent": f"Capivara Cloud ({cred.get('email_contato') or 'contato@capivara'})",
            }
            for evento in eventos:
                r = cliente.post(
                    f"{base}/webhooks", headers=cab, json={"event": evento, "url": url}
                )
                criados.append({"evento": evento, "status": r.status_code})
        elif plataforma == "shopify":
            base = f"https://{cred.get('loja')}.myshopify.com/admin/api/2024-10"
            cab = {"X-Shopify-Access-Token": cred["access_token"]}
            for evento in eventos:
                r = cliente.post(
                    f"{base}/webhooks.json",
                    headers=cab,
                    json={"webhook": {"topic": evento, "address": url, "format": "json"}},
                )
                criados.append({"evento": evento, "status": r.status_code})
        elif plataforma == "vtex":
            base = LOJAS["vtex"]["base"].format(
                conta=cred.get("conta"), ambiente=cred.get("ambiente") or "vtexcommercestable"
            )
            cab = {
                "X-VTEX-API-AppKey": str(cred.get("app_key")),
                "X-VTEX-API-AppToken": str(cred.get("app_token")),
            }
            r = cliente.post(
                f"{base}/api/orders/hook/config",
                headers=cab,
                json={"filter": {"type": "FromWorkflow", "status": eventos}, "hook": {"url": url}},
            )
            criados.append({"evento": ",".join(eventos), "status": r.status_code})
        else:
            raise ValueError(
                f"Em {PLATAFORMAS.get(plataforma, plataforma)} o webhook é cadastrado no painel "
                f"do app: use o endereço {url}"
            )
    return {"url": url, "criados": criados, "ok": all(200 <= c["status"] < 300 for c in criados)}
