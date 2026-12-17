from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request

from .config import AUTH_ATIVO, COOKIE_SESSAO
from .security import hash_token

PAPEL_ADMIN = "admin"
PAPEL_DBA = "dba"
NOME_DBA = "Administrador DBA"
EMAIL_DBA = "dba@capivara.local"
PERMISSOES_DBA = ("painel.ver", "bases.ver", "bases.gerir", "bases.apagar")

PERMISSOES: dict[str, str] = {
    "painel.ver": "Ver painel e resumo",
    "workflows.ver": "Ver fluxos",
    "workflows.gerir": "Criar, editar e excluir fluxos",
    "workflows.executar": "Executar fluxos manualmente",
    "execucoes.ver": "Ver histórico e trace",
    "agendamentos.ver": "Ver agendamentos",
    "agendamentos.gerir": "Criar, pausar e excluir agendamentos",
    "credenciais.ver": "Ver credenciais mascaradas",
    "credenciais.gerir": "Criar e remover credenciais",
    "bases.ver": "Ver as tabelas de Minhas bases",
    "bases.gerir": "Criar, editar e importar tabelas em Minhas bases",
    "bases.apagar": "Apagar linhas, colunas e tabelas em Minhas bases",
    "usuarios.gerir": "Gerir usuários, papéis e empresas",
    "auditoria.ver": "Ver auditoria de acessos",
    "webhooks.disparar": "Disparar fluxos por webhook",
    "marketing.gerir": "Marca do e-mail, descadastros e conversões",
    "metricas.ver": "Ver métricas por fluxo",
    "jornadas.gerir": "Ver e tirar contatos das jornadas",
    "planos.gerir": "Gerir planos e assinaturas (operador do SaaS)",
}

PERMISSOES_PADRAO = list(PERMISSOES)


def todas_permissoes() -> list[str]:
    return list(PERMISSOES)


def identidade_aberta() -> dict[str, Any]:
    return {
        "id": "local",
        "nome": "Capivara",
        "email": "modo aberto",
        "admin": True,
        "ativo": True,
        "permissoes": todas_permissoes(),
        "autenticado": True,
        "auth": False,
        "modo": "aberto",
    }


def token_do_pedido(request: Request) -> str | None:
    cookie = request.cookies.get(COOKIE_SESSAO)
    if cookie:
        return cookie
    cabecalho = request.headers.get("Authorization", "")
    if cabecalho.lower().startswith("bearer "):
        return cabecalho[7:].strip()
    return None


def usuario_atual(request: Request) -> dict[str, Any] | None:
    if not AUTH_ATIVO:
        return identidade_aberta()
    token = token_do_pedido(request)
    if not token:
        return None
    from . import db

    return db.validar_sessao(token)


def identidade(request: Request) -> dict[str, Any]:
    if not AUTH_ATIVO:
        return identidade_aberta()
    usuario = usuario_atual(request)
    if usuario:
        return usuario
    return {
        "id": "",
        "nome": "Visitante",
        "email": "",
        "admin": False,
        "ativo": False,
        "permissoes": [],
        "autenticado": False,
        "auth": True,
        "modo": "login",
    }


def usuario_logado(request: Request) -> dict[str, Any]:
    usuario = usuario_atual(request)
    if not usuario:
        raise HTTPException(status_code=401, detail="Faça login para continuar.")
    return usuario


def exigir(permissao: str):
    def dependencia(request: Request) -> dict[str, Any]:
        if not AUTH_ATIVO:
            return identidade_aberta()
        usuario = usuario_atual(request)
        if not usuario:
            raise HTTPException(status_code=401, detail="Faça login para continuar.")
        if not usuario.get("admin") and permissao not in usuario.get("permissoes", []):
            raise HTTPException(status_code=403, detail="Sem permissão para esta ação.")
        return usuario

    return dependencia


def contexto(request: Request) -> tuple[str, str]:
    usuario = usuario_atual(request)
    ator = usuario.get("email") or usuario.get("nome") if usuario else "anônimo"
    return ator or "anônimo", request.client.host if request.client else "desconhecido"


def token_hash(token: str) -> str:
    return hash_token(token)
