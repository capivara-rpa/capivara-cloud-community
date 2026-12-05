"""Conectores de loja e e-commerce (C4): Nuvemshop, Mercado Pago, Bling, Tiny, Melhor Envio,
Shopify, VTEX, Mercado Livre, Brevo e SendGrid.

Cada loja é uma ficha declarativa: URL base (com campos da credencial), como autenticar e
as ações (método + caminho). ``{id}`` e ``{id2}`` vêm dos campos do nó e são escapados
(não dá para "sair" do caminho da API). Consulta e corpo aceitam JSON; algumas ações
montam o corpo a partir de campos simples (PIX no Mercado Pago, e-mail no Brevo/SendGrid).
"""

from __future__ import annotations

import uuid
from typing import Any
from urllib.parse import quote

import httpx

from .template import json_ou_texto, validar_url

# acao: (método, caminho, rótulo de id, rótulo de id2)
LOJAS: dict[str, dict[str, Any]] = {
    "nuvemshop": {
        "nome": "Nuvemshop",
        "cor": "#2C3357",
        "descricao": "Pedidos, produtos, estoque e clientes da sua loja Nuvemshop.",
        "docs": "https://tiendanube.github.io/api-documentation/",
        "base": "https://api.nuvemshop.com.br/v1/{loja_id}",
        "auth": ("header", "Authentication", "bearer {access_token}"),
        "headers": {"User-Agent": "Capivara Cloud ({email_contato})"},
        "credencial": {
            "access_token": "token-do-app",
            "loja_id": "123456",
            "email_contato": "voce@empresa.com.br",
        },
        "acoes": {
            "listar_pedidos": ("GET", "orders", None, None),
            "obter_pedido": ("GET", "orders/{id}", "ID do pedido", None),
            "marcar_enviado": ("POST", "orders/{id}/fulfill", "ID do pedido", None),
            "listar_produtos": ("GET", "products", None, None),
            "obter_produto": ("GET", "products/{id}", "ID do produto", None),
            "atualizar_variante": (
                "PUT",
                "products/{id}/variants/{id2}",
                "ID do produto",
                "ID da variante",
            ),
            "listar_clientes": ("GET", "customers", None, None),
            "obter_cliente": ("GET", "customers/{id}", "ID do cliente", None),
        },
    },
    "mercado_pago": {
        "nome": "Mercado Pago",
        "cor": "#009EE3",
        "descricao": "Cobranças PIX, links de pagamento, consultas e estornos.",
        "docs": "https://www.mercadopago.com.br/developers/pt/reference",
        "base": "https://api.mercadopago.com",
        "auth": ("bearer", "{access_token}"),
        "credencial": {"access_token": "APP_USR-..."},
        "acoes": {
            "criar_pix": ("POST", "v1/payments", None, None),
            "obter_pagamento": ("GET", "v1/payments/{id}", "ID do pagamento", None),
            "buscar_pagamentos": ("GET", "v1/payments/search", None, None),
            "criar_link_pagamento": ("POST", "checkout/preferences", None, None),
            "estornar": ("POST", "v1/payments/{id}/refunds", "ID do pagamento", None),
        },
    },
    "bling": {
        "nome": "Bling",
        "cor": "#3BB54A",
        "descricao": "ERP: pedidos de venda, produtos, contatos e situação dos pedidos (API v3).",
        "docs": "https://developer.bling.com.br/referencia",
        "base": "https://api.bling.com.br/Api/v3",
        "auth": ("bearer", "{access_token}"),
        "credencial": {"access_token": "token-oauth"},
        "acoes": {
            "listar_pedidos": ("GET", "pedidos/vendas", None, None),
            "obter_pedido": ("GET", "pedidos/vendas/{id}", "ID do pedido", None),
            "criar_pedido": ("POST", "pedidos/vendas", None, None),
            "mudar_situacao": (
                "PATCH",
                "pedidos/vendas/{id}/situacoes/{id2}",
                "ID do pedido",
                "ID da situação",
            ),
            "listar_produtos": ("GET", "produtos", None, None),
            "listar_contatos": ("GET", "contatos", None, None),
            "criar_contato": ("POST", "contatos", None, None),
        },
    },
    "tiny": {
        "nome": "Tiny ERP",
        "cor": "#1E88E5",
        "descricao": "ERP Tiny (Olist): pedidos, produtos, contatos e notas fiscais (API 2.0).",
        "docs": "https://tiny.com.br/api-docs/api",
        "base": "https://api.tiny.com.br/api2",
        "auth": ("query", "token", "{token}"),
        "consulta_padrao": {"formato": "json"},
        "credencial": {"token": "seu-token-da-api"},
        "acoes": {
            "pesquisar_pedidos": ("GET", "pedidos.pesquisa.php", None, None),
            "obter_pedido": ("GET", "pedido.obter.php?id={id}", "ID do pedido", None),
            "pesquisar_produtos": ("GET", "produtos.pesquisa.php", None, None),
            "obter_produto": ("GET", "produto.obter.php?id={id}", "ID do produto", None),
            "pesquisar_contatos": ("GET", "contatos.pesquisa.php", None, None),
            "obter_nota_fiscal": ("GET", "nota.fiscal.obter.php?id={id}", "ID da nota", None),
        },
    },
    "melhor_envio": {
        "nome": "Melhor Envio",
        "cor": "#2E6BE6",
        "descricao": "Cotação de frete, carrinho de etiquetas, pedidos e rastreio.",
        "docs": "https://docs.melhorenvio.com.br/reference",
        "base": "https://{servidor}/api/v2",
        "auth": ("bearer", "{token}"),
        "headers": {"User-Agent": "Capivara Cloud ({email_contato})"},
        "credencial": {
            "token": "token-do-app",
            "email_contato": "voce@empresa.com.br",
            "servidor": "melhorenvio.com.br",
        },
        "padroes": {"servidor": "melhorenvio.com.br"},
        "acoes": {
            "calcular_frete": ("POST", "me/shipment/calculate", None, None),
            "adicionar_ao_carrinho": ("POST", "me/cart", None, None),
            "listar_pedidos": ("GET", "me/orders", None, None),
            "rastrear": ("POST", "me/shipment/tracking", None, None),
        },
    },
    "shopify": {
        "nome": "Shopify",
        "cor": "#5E8E3E",
        "descricao": "Pedidos, produtos, clientes e estoque (Admin REST API).",
        "docs": "https://shopify.dev/docs/api/admin-rest",
        "base": "https://{loja}.myshopify.com/admin/api/2024-10",
        "auth": ("header", "X-Shopify-Access-Token", "{access_token}"),
        "credencial": {"access_token": "shpat_...", "loja": "minha-loja"},
        "acoes": {
            "listar_pedidos": ("GET", "orders.json", None, None),
            "obter_pedido": ("GET", "orders/{id}.json", "ID do pedido", None),
            "listar_produtos": ("GET", "products.json", None, None),
            "listar_clientes": ("GET", "customers.json", None, None),
            "definir_estoque": ("POST", "inventory_levels/set.json", None, None),
        },
    },
    "vtex": {
        "nome": "VTEX",
        "cor": "#F71963",
        "descricao": "Pedidos (OMS), SKUs e estoque por depósito.",
        "docs": "https://developers.vtex.com/docs/api-reference",
        "base": "https://{conta}.{ambiente}.com.br",
        "auth": (
            "headers",
            {"X-VTEX-API-AppKey": "{app_key}", "X-VTEX-API-AppToken": "{app_token}"},
        ),
        "credencial": {
            "conta": "minhaloja",
            "ambiente": "vtexcommercestable",
            "app_key": "vtexappkey-...",
            "app_token": "...",
        },
        "padroes": {"ambiente": "vtexcommercestable"},
        "acoes": {
            "listar_pedidos": ("GET", "api/oms/pvt/orders", None, None),
            "obter_pedido": ("GET", "api/oms/pvt/orders/{id}", "ID do pedido", None),
            "obter_sku": ("GET", "api/catalog/pvt/stockkeepingunit/{id}", "ID do SKU", None),
            "atualizar_estoque": (
                "PUT",
                "api/logistics/pvt/inventory/skus/{id}/warehouses/{id2}",
                "ID do SKU",
                "ID do depósito",
            ),
        },
    },
    "mercado_livre": {
        "nome": "Mercado Livre",
        "cor": "#FFE600",
        "descricao": "Pedidos, anúncios e perguntas de compradores.",
        "docs": "https://developers.mercadolivre.com.br/pt_br/api-docs-pt-br",
        "base": "https://api.mercadolibre.com",
        "auth": ("bearer", "{access_token}"),
        "credencial": {"access_token": "APP_USR-...", "usuario_id": "123456789"},
        "acoes": {
            "listar_pedidos": ("GET", "orders/search?seller={usuario_id}", None, None),
            "obter_pedido": ("GET", "orders/{id}", "ID do pedido", None),
            "obter_anuncio": ("GET", "items/{id}", "ID do anúncio", None),
            "atualizar_anuncio": ("PUT", "items/{id}", "ID do anúncio", None),
            "listar_perguntas": ("GET", "questions/search?seller_id={usuario_id}", None, None),
            "responder_pergunta": ("POST", "answers", None, None),
        },
    },
    "brevo": {
        "nome": "Brevo",
        "cor": "#0B996E",
        "descricao": "E-mail transacional e listas de contatos (ex-Sendinblue).",
        "docs": "https://developers.brevo.com/reference",
        "base": "https://api.brevo.com/v3",
        "auth": ("header", "api-key", "{api_key}"),
        "credencial": {
            "api_key": "xkeysib-...",
            "remetente": "loja@empresa.com.br",
            "remetente_nome": "Minha loja",
        },
        "acoes": {
            "enviar_email": ("POST", "smtp/email", None, None),
            "criar_contato": ("POST", "contacts", None, None),
            "obter_contato": ("GET", "contacts/{id}", "E-mail ou ID do contato", None),
            "adicionar_a_lista": ("POST", "contacts/lists/{id}/contacts/add", "ID da lista", None),
        },
    },
    "sendgrid": {
        "nome": "SendGrid",
        "cor": "#1A82E2",
        "descricao": "E-mail transacional e contatos de marketing.",
        "docs": "https://www.twilio.com/docs/sendgrid/api-reference",
        "base": "https://api.sendgrid.com/v3",
        "auth": ("bearer", "{api_key}"),
        "credencial": {
            "api_key": "SG....",
            "remetente": "loja@empresa.com.br",
            "remetente_nome": "Minha loja",
        },
        "acoes": {
            "enviar_email": ("POST", "mail/send", None, None),
            "adicionar_contatos": ("PUT", "marketing/contacts", None, None),
        },
    },
}

TIPOS = set(LOJAS)


def _preencher(modelo: str, valores: dict[str, Any], *, escapar: bool) -> str:
    class Valores(dict):
        def __missing__(self, chave: str) -> str:
            raise ValueError(f"Configure '{chave}' (na credencial ou no nó).")

    seguros = {
        chave: quote(str(valor), safe="") if escapar else str(valor)
        for chave, valor in valores.items()
        if valor not in (None, "")
    }
    return modelo.format_map(Valores(seguros))


def _corpo_pronto(tipo: str, acao: str, config: dict[str, Any], cred: dict[str, Any]) -> Any:
    if config.get("corpo") not in (None, ""):
        return json_ou_texto(config["corpo"], config["corpo"])
    if tipo == "mercado_pago" and acao == "criar_pix":
        valor = float(str(config.get("valor") or 0).replace(",", "."))
        if valor <= 0 or not config.get("email"):
            raise ValueError("Informe valor e e-mail do pagador para o PIX.")
        return {
            "transaction_amount": round(valor, 2),
            "description": str(config.get("descricao") or "Pedido"),
            "payment_method_id": "pix",
            "payer": {"email": str(config["email"])},
        }
    if tipo in {"brevo", "sendgrid"} and acao == "enviar_email":
        if not config.get("para") or not config.get("assunto"):
            raise ValueError("Informe destinatário e assunto.")
        remetente = str(cred.get("remetente") or "")
        nome = str(cred.get("remetente_nome") or "")
        html = str(config.get("html") or config.get("texto") or "")
        if tipo == "brevo":
            return {
                "sender": {"email": remetente, "name": nome},
                "to": [{"email": str(config["para"])}],
                "subject": str(config["assunto"]),
                "htmlContent": html,
            }
        return {
            "personalizations": [{"to": [{"email": str(config["para"])}]}],
            "from": {"email": remetente, "name": nome},
            "subject": str(config["assunto"]),
            "content": [{"type": "text/html", "value": html}],
        }
    return None


def executar_loja(tipo: str, config: dict[str, Any], cred: dict[str, Any]) -> dict[str, Any]:
    loja = LOJAS[tipo]
    acao = str(config.get("acao") or next(iter(loja["acoes"])))
    if acao not in loja["acoes"]:
        raise ValueError(f"Ação desconhecida em {loja['nome']}: {acao}")
    if not cred:
        raise ValueError(f"Selecione a credencial de {loja['nome']}.")
    metodo, caminho, rotulo_id, rotulo_id2 = loja["acoes"][acao]
    valores = {**loja.get("padroes", {}), **cred}
    for chave, rotulo in (("id", rotulo_id), ("id2", rotulo_id2)):
        if rotulo:
            if config.get(chave) in (None, ""):
                raise ValueError(f"Informe {rotulo}.")
            valores[chave] = config[chave]
    base = _preencher(loja["base"], valores, escapar=True).rstrip("/")
    validar_url(base)
    caminho_final = _preencher(caminho, valores, escapar=True)
    url = f"{base}/{caminho_final}"
    headers = {"Accept": "application/json"}
    for nome, modelo in loja.get("headers", {}).items():
        headers[nome] = _preencher(modelo, valores, escapar=False)
    params = dict(loja.get("consulta_padrao", {}))
    consulta = json_ou_texto(config.get("consulta"), {}) or {}
    if not isinstance(consulta, dict):
        raise ValueError("Consulta precisa ser um objeto JSON.")
    params.update(consulta)
    autenticacao = loja["auth"]
    if autenticacao[0] == "bearer":
        headers["Authorization"] = "Bearer " + _preencher(autenticacao[1], valores, escapar=False)
    elif autenticacao[0] == "header":
        headers[autenticacao[1]] = _preencher(autenticacao[2], valores, escapar=False)
    elif autenticacao[0] == "headers":
        for nome, modelo in autenticacao[1].items():
            headers[nome] = _preencher(modelo, valores, escapar=False)
    elif autenticacao[0] == "query":
        params[autenticacao[1]] = _preencher(autenticacao[2], valores, escapar=False)
    if tipo == "mercado_pago" and metodo == "POST":
        headers["X-Idempotency-Key"] = str(config.get("chave_idempotencia") or uuid.uuid4())
    corpo = _corpo_pronto(tipo, acao, config, cred)
    pedido: dict[str, Any] = {
        "method": metodo,
        "url": url,
        "headers": headers,
        "params": params,
        "timeout": 30,
        "follow_redirects": False,
    }
    if corpo not in (None, "") and metodo != "GET":
        pedido["json" if isinstance(corpo, (dict, list)) else "content"] = corpo
    with httpx.Client() as cliente:
        resposta = cliente.request(**pedido)
    texto = resposta.text[:20000]
    try:
        dados = resposta.json()
    except ValueError:
        dados = None
    if resposta.status_code >= 400:
        raise ValueError(f"{loja['nome']} respondeu HTTP {resposta.status_code}: {texto[:600]}")
    return {"loja": loja["nome"], "acao": acao, "status": resposta.status_code, "json": dados}
