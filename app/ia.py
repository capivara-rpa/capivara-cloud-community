"""Descrição com IA opcional (C9): a chave de IA do próprio cliente preenche uma ficha validada.

Sem IA configurada, o "O que você quer automatizar?" continua 100% local (``intencao``).
Com IA (Configurações → IA: provedor + credencial com ``api_key``):

1. o motor local escolhe até 6 modelos candidatos (barato, sem IA);
2. só esses candidatos — com os parâmetros que dá para preencher a partir do texto — vão
   para a IA, que devolve ``modelo_id`` + ``parametros`` por *tool calling* (JSON forçado);
3. a resposta é **validada**: modelo precisa ser um dos candidatos, só entram parâmetros
   conhecidos e seguros (nunca credenciais, tabelas ou colunas, que dependem do banco do
   cliente), números viram número. O usuário revisa a ficha antes de criar o fluxo.

O texto digitado vai para o provedor escolhido pelo cliente, com a chave dele.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from . import db, intencao, modelos_prontos

PROVEDORES = {
    "anthropic": {"modelo": "claude-sonnet-5-5", "url": "https://api.anthropic.com/v1/messages"},
    "openai": {"modelo": "gpt-4.1-mini", "url": "https://api.openai.com/v1/chat/completions"},
}
MAX_CANDIDATOS = 6
SISTEMA = (
    "Você ajuda pequenas empresas brasileiras a criar automações no Capivara Cloud. "
    "Escolha, entre os modelos candidatos, o que melhor atende ao pedido e preencha só os "
    "parâmetros que o pedido deixa claros (textos de mensagem, assunto, horários, prazos, "
    "valores). Escreva mensagens em português do Brasil, curtas e cordiais, e mantenha "
    "marcadores como {{ entrada.nome }} quando existirem no padrão. Não invente nomes de "
    "tabelas, colunas ou credenciais."
)


def obter_config() -> dict[str, Any]:
    with db.conectar() as conn:
        linha = conn.execute("SELECT valor FROM configuracoes WHERE chave = 'ia'").fetchone()
    dados = json.loads(linha["valor"]) if linha and linha["valor"] else {}
    return {
        "provedor": dados.get("provedor") or "",
        "credencial": dados.get("credencial") or "",
        "modelo": dados.get("modelo") or "",
        "ativa": bool(dados.get("provedor") and dados.get("credencial")),
    }


def salvar_config(provedor: str, credencial: str, modelo: str = "") -> dict[str, Any]:
    if provedor and provedor not in PROVEDORES:
        raise ValueError("Provedor de IA: anthropic ou openai.")
    if provedor and not db.obter_credencial(credencial):
        raise ValueError("Escolha uma credencial existente com a api_key do provedor.")
    with db.conectar() as conn:
        conn.execute(
            "INSERT INTO configuracoes (chave, valor) VALUES ('ia', ?) "
            "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
            (
                json.dumps(
                    {"provedor": provedor, "credencial": credencial, "modelo": modelo.strip()}
                ),
            ),
        )
    return obter_config()


def _editavel(parametro: dict[str, Any]) -> bool:
    return (
        parametro["tipo"] in {"text", "textarea", "number", "select"}
        and not parametro.get("coluna")
        and not parametro.get("lista")
        and not parametro.get("cabecalho")
        and parametro["tipo"] != "credencial"
    )


def candidatos(texto: str) -> list[dict[str, Any]]:
    sugestoes = intencao.sugerir(texto)["sugestoes"]
    ids: list[str] = []
    for sugestao in sugestoes:
        for modelo_id in [sugestao["recomendado"], *[v["id"] for v in sugestao["variantes"]]]:
            if modelo_id not in ids:
                ids.append(modelo_id)
    if not ids:
        ids = [m["id"] for m in modelos_prontos.MODELOS]
    resultado = []
    for modelo_id in ids[:MAX_CANDIDATOS]:
        modelo = modelos_prontos.MODELOS_POR_ID[modelo_id]
        resultado.append(
            {
                "id": modelo["id"],
                "titulo": modelo["titulo"],
                "canal": modelo["canal_nome"],
                "descricao": modelo["descricao"],
                "parametros": [
                    {
                        "nome": p["nome"],
                        "rotulo": p["rotulo"],
                        "tipo": p["tipo"],
                        "padrao": p["padrao"],
                        **({"opcoes": p["opcoes"]} if p.get("opcoes") else {}),
                    }
                    for p in modelo["parametros"]
                    if _editavel(p)
                ],
            }
        )
    return resultado


def _esquema(ids: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "modelo_id": {"type": "string", "enum": ids},
            "parametros": {
                "type": "object",
                "additionalProperties": {"type": ["string", "number"]},
            },
            "explicacao": {
                "type": "string",
                "description": "Uma frase dizendo por que este modelo.",
            },
        },
        "required": ["modelo_id", "parametros", "explicacao"],
    }


def _chamar(
    provedor: str, chave: str, modelo: str, texto: str, lista: list[dict[str, Any]]
) -> dict[str, Any]:
    pedido = f"Pedido do cliente: {texto}\n\nModelos candidatos (JSON):\n" + json.dumps(
        lista, ensure_ascii=False
    )
    esquema = _esquema([item["id"] for item in lista])
    if provedor == "anthropic":
        resposta = httpx.post(
            PROVEDORES["anthropic"]["url"],
            headers={
                "x-api-key": chave,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": modelo,
                "max_tokens": 1500,
                "system": SISTEMA,
                "tools": [
                    {
                        "name": "preencher_ficha",
                        "description": "Escolhe o modelo e preenche a ficha.",
                        "input_schema": esquema,
                    }
                ],
                "tool_choice": {"type": "tool", "name": "preencher_ficha"},
                "messages": [{"role": "user", "content": pedido}],
            },
            timeout=60,
        )
        if resposta.status_code >= 400:
            raise ValueError(f"IA respondeu HTTP {resposta.status_code}: {resposta.text[:300]}")
        for bloco in resposta.json().get("content") or []:
            if bloco.get("type") == "tool_use":
                return bloco.get("input") or {}
        raise ValueError("A IA não devolveu a ficha preenchida.")
    resposta = httpx.post(
        PROVEDORES["openai"]["url"],
        headers={"Authorization": f"Bearer {chave}"},
        json={
            "model": modelo,
            "messages": [
                {"role": "system", "content": SISTEMA},
                {"role": "user", "content": pedido},
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "preencher_ficha",
                        "description": "Escolhe o modelo e preenche a ficha.",
                        "parameters": esquema,
                    },
                }
            ],
            "tool_choice": {"type": "function", "function": {"name": "preencher_ficha"}},
        },
        timeout=60,
    )
    if resposta.status_code >= 400:
        raise ValueError(f"IA respondeu HTTP {resposta.status_code}: {resposta.text[:300]}")
    chamadas = ((resposta.json().get("choices") or [{}])[0].get("message") or {}).get(
        "tool_calls"
    ) or []
    if not chamadas:
        raise ValueError("A IA não devolveu a ficha preenchida.")
    return json.loads(chamadas[0]["function"]["arguments"] or "{}")


def validar(resposta: dict[str, Any], lista: list[dict[str, Any]]) -> dict[str, Any]:
    por_id = {item["id"]: item for item in lista}
    modelo_id = str(resposta.get("modelo_id") or "")
    if modelo_id not in por_id:
        raise ValueError("A IA escolheu um modelo fora da lista; tente descrever de outro jeito.")
    permitidos = {p["nome"]: p for p in por_id[modelo_id]["parametros"]}
    parametros: dict[str, Any] = {}
    for nome, valor in (resposta.get("parametros") or {}).items():
        regra = permitidos.get(nome)
        if not regra or valor in (None, ""):
            continue
        if regra["tipo"] == "number":
            try:
                valor = float(str(valor).replace(",", "."))
            except ValueError:
                continue
        elif regra.get("opcoes") and str(valor) not in [str(o) for o in regra["opcoes"]]:
            continue
        else:
            valor = str(valor)[:2000]
        parametros[nome] = valor
    modelo = modelos_prontos.MODELOS_POR_ID[modelo_id]
    return {
        "modelo_id": modelo_id,
        "titulo": modelo["titulo"],
        "canal": modelo["canal_nome"],
        "parametros": parametros,
        "explicacao": str(resposta.get("explicacao") or "")[:400],
        "fonte": "ia",
    }


def interpretar(texto: str, chamar: Any = None) -> dict[str, Any]:
    config = obter_config()
    if not config["ativa"]:
        raise ValueError(
            "IA não configurada. Use a descrição sem IA ou configure em Marketing → IA."
        )
    cred = (db.obter_credencial(config["credencial"], mascarar_dados=False) or {}).get(
        "dados"
    ) or {}
    chave = str(cred.get("api_key") or cred.get("token") or "")
    if not chave:
        raise ValueError("A credencial da IA precisa do campo api_key.")
    lista = candidatos(texto)
    modelo = config["modelo"] or PROVEDORES[config["provedor"]]["modelo"]
    resposta = (chamar or _chamar)(config["provedor"], chave, modelo, texto, lista)
    return validar(resposta, lista)
