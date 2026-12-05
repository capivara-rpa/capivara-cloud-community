"""Conector "Lagoa" (C14): o Cloud dispara robôs na Lagoa e reage quando eles terminam.

- **Ação Lagoa**: disparar um job (``POST /api/orq/jobs`` com ``{processo, entrada}``),
  consultar ou esperar até terminar. Credencial ``lagoa``: ``url`` + ``token`` (chave
  ``capi_...`` criada na aba Integrações da Lagoa com a permissão ``jobs.disparar``).
- **Gatilho "Evento da Lagoa"**: na Lagoa, crie um aviso do tipo webhook apontando para
  ``/api/lagoa/eventos/<id-do-fluxo>`` com um segredo; o Cloud confere a assinatura
  ``X-Capivara-Assinatura: sha256=...`` (HMAC do corpo) antes de rodar o fluxo.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any
from urllib.parse import quote

import httpx

from .template import json_ou_texto, validar_url

ACOES = ["disparar_job", "consultar_job", "esperar_job"]
STATUS_FINAIS = {"concluido", "falhou", "cancelado"}


def _base(cred: dict[str, Any]) -> tuple[str, dict[str, str]]:
    url = str(cred.get("url") or "").strip().rstrip("/")
    token = str(cred.get("token") or "").strip()
    if not url or not token:
        raise ValueError("A credencial da Lagoa precisa de url e token (chave capi_...).")
    validar_url(url)
    return url, {"Authorization": f"Bearer {token}", "Accept": "application/json"}


def _pedir(metodo: str, url: str, headers: dict[str, str], corpo: Any = None) -> dict[str, Any]:
    with httpx.Client() as cliente:
        resposta = cliente.request(metodo, url, headers=headers, json=corpo, timeout=30)
    try:
        dados = resposta.json()
    except ValueError:
        dados = {}
    if resposta.status_code >= 400:
        raise ValueError(
            f"Lagoa respondeu HTTP {resposta.status_code}: "
            f"{dados.get('erro') or resposta.text[:300]}"
        )
    return dados


def executar_lagoa(
    config: dict[str, Any], cred: dict[str, Any], dormir: Any = time.sleep
) -> dict[str, Any]:
    acao = str(config.get("acao") or "disparar_job")
    if acao not in ACOES:
        raise ValueError(f"Ação desconhecida na Lagoa: {acao}")
    base, headers = _base(cred)
    if acao == "disparar_job":
        processo = str(config.get("processo") or "").strip()
        if not processo:
            raise ValueError("Informe o nome da automação (processo) na Lagoa.")
        entrada = json_ou_texto(config.get("entrada"), {}) or {}
        if not isinstance(entrada, dict):
            raise ValueError("Entrada do job precisa ser um objeto JSON.")
        job = (
            _pedir(
                "POST", f"{base}/api/orq/jobs", headers, {"processo": processo, "entrada": entrada}
            ).get("job")
            or {}
        )
        return {"job_id": job.get("id"), "status": job.get("status"), "processo": processo}
    job_id = str(config.get("job_id") or "").strip()
    if not job_id.isdigit():
        raise ValueError("Informe o número do job.")
    url = f"{base}/api/orq/jobs/{quote(job_id)}"
    if acao == "consultar_job":
        job = _pedir("GET", url, headers).get("job") or {}
        return {
            "job_id": job.get("id"),
            "status": job.get("status"),
            "mensagem": job.get("mensagem"),
            "terminou": job.get("status") in STATUS_FINAIS,
        }
    tempo_max = max(5, min(int(config.get("tempo_max") or 120), 600))
    limite = time.monotonic() + tempo_max
    while True:
        job = _pedir("GET", url, headers).get("job") or {}
        if job.get("status") in STATUS_FINAIS:
            if (
                job["status"] != "concluido"
                and str(config.get("falhar_se_robo_falhar", "true")).lower() != "false"
            ):
                raise ValueError(
                    f"O robô terminou como {job['status']}: {job.get('mensagem') or ''}"
                )
            return {
                "job_id": job.get("id"),
                "status": job["status"],
                "mensagem": job.get("mensagem"),
                "terminou": True,
            }
        if time.monotonic() >= limite:
            raise ValueError(
                f"O job {job_id} não terminou em {tempo_max}s (status {job.get('status')})."
            )
        dormir(3)


def assinatura_ok(segredo: str, corpo: bytes, cabecalho: str | None) -> bool:
    if not segredo or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(cabecalho[7:], esperado)
