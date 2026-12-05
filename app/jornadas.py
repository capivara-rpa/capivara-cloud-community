"""Jornadas (C6): execuções que esperam dias por contato e continuam sozinhas.

Um nó **Esperar** pausa a execução: o contexto (entrada, passos, variáveis) vai para a
tabela ``esperas`` e a execução fica ``aguardando``. O agendador chama
:func:`retomar_vencidas` a cada ciclo; quem venceu continua do nó seguinte.

**Sair ao comprar**: com "sair se converteu" marcado e um ``contato`` na espera, uma
conversão registrada para esse contato depois do início da jornada (nó "Registrar
conversão" ou ``POST /api/conversoes``) encerra a jornada em vez de continuar.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from . import db

logger = logging.getLogger("capivara.jornadas")


def _json(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False, default=str)


def _verdadeiro(valor: Any) -> bool:
    return str(valor).strip().lower() in {"true", "1", "sim", "on", "yes"}


def pausar(run: Any, pausa: Any) -> dict[str, Any]:
    """Guarda a execução pausada (chamado pelo motor)."""
    contato = str(pausa.config.get("contato") or "").strip().lower() or None
    espera = {
        "id": db.novo_id(),
        "execucao_id": run.execucao["id"],
        "workflow_id": run.workflow["id"],
        "no_id": pausa.no["id"],
        "proximo_no": (pausa.proximo or {}).get("target"),
        "contato": contato,
        "sair_se_converteu": int(_verdadeiro(pausa.config.get("sair_se_converteu"))),
        "retomar_em": pausa.retomar_em.isoformat(timespec="seconds"),
    }
    with db.conectar() as conn:
        conn.execute(
            """
            INSERT INTO esperas (id, execucao_id, workflow_id, no_id, proximo_no, contexto,
                                 contato, sair_se_converteu, retomar_em, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                espera["id"],
                espera["execucao_id"],
                espera["workflow_id"],
                espera["no_id"],
                espera["proximo_no"],
                _json(run.contexto),
                contato,
                espera["sair_se_converteu"],
                espera["retomar_em"],
                db.agora(),
            ),
        )
    db.registrar_passo(
        run.execucao["id"],
        node_id=pausa.no["id"],
        node_nome=pausa.no["nome"],
        tipo="esperar",
        status="aguardando",
        inicio=db.agora(),
        fim=None,
        duracao_ms=0,
        entrada={"config": pausa.config},
        saida={"retomar_em": espera["retomar_em"], "contato": contato},
    )
    return espera


def _da_linha(linha: Any) -> dict[str, Any]:
    dados = dict(linha)
    dados["contexto"] = json.loads(dados["contexto"] or "{}")
    dados["sair_se_converteu"] = bool(dados["sair_se_converteu"])
    return dados


def listar(
    status: str | None = "aguardando", workflow_id: str | None = None, limite: int = 200
) -> list[dict[str, Any]]:
    sql = (
        "SELECT e.id, e.execucao_id, e.workflow_id, w.nome AS workflow_nome, e.no_id, "
        "e.contato, e.sair_se_converteu, e.retomar_em, e.status, e.criado_em, e.concluido_em "
        "FROM esperas e LEFT JOIN workflows w ON w.id = e.workflow_id WHERE 1 = 1"
    )
    parametros: list[Any] = []
    if status:
        sql += " AND e.status = ?"
        parametros.append(status)
    if workflow_id:
        sql += " AND e.workflow_id = ?"
        parametros.append(workflow_id)
    sql += " ORDER BY e.retomar_em LIMIT ?"
    parametros.append(limite)
    with db.conectar() as conn:
        linhas = conn.execute(sql, parametros).fetchall()
    return [
        {**dict(linha), "sair_se_converteu": bool(linha["sair_se_converteu"])} for linha in linhas
    ]


def resumo() -> dict[str, Any]:
    with db.conectar() as conn:
        linhas = conn.execute(
            "SELECT status, COUNT(*) AS total FROM esperas GROUP BY status"
        ).fetchall()
    return {linha["status"]: linha["total"] for linha in linhas}


def _converteu(contato: str, desde: str) -> bool:
    with db.conectar() as conn:
        linha = conn.execute(
            "SELECT 1 FROM conversoes WHERE contato = ? AND criado_em >= ? LIMIT 1",
            (contato, desde),
        ).fetchone()
    return linha is not None


def _encerrar(
    espera: dict[str, Any], status_espera: str, status_execucao: str, mensagem: str
) -> None:
    with db.conectar() as conn:
        conn.execute(
            "UPDATE esperas SET status = ?, concluido_em = ? WHERE id = ?",
            (status_espera, db.agora(), espera["id"]),
        )
    db.registrar_passo(
        espera["execucao_id"],
        node_id=espera["no_id"],
        node_nome="Jornada encerrada",
        tipo="esperar",
        status="concluido",
        inicio=db.agora(),
        fim=db.agora(),
        duracao_ms=0,
        entrada={},
        saida={"mensagem": mensagem},
    )
    db.finalizar_execucao(espera["execucao_id"], status_execucao, None)


def retomar(espera: dict[str, Any]) -> dict[str, Any] | None:
    from .engine import retomar_execucao

    execucao = db.obter_execucao(espera["execucao_id"]) or {}
    if (
        espera["sair_se_converteu"]
        and espera.get("contato")
        and _converteu(espera["contato"], execucao.get("inicio") or espera["criado_em"])
    ):
        _encerrar(espera, "saiu", "concluido", "Contato converteu: saiu da jornada.")
        return {**(db.obter_execucao(espera["execucao_id"]) or {}), "saiu": True}
    workflow = db.obter_workflow(espera["workflow_id"])
    if not workflow:
        _encerrar(espera, "cancelada", "erro", "O fluxo foi apagado durante a espera.")
        return None
    with db.conectar() as conn:
        conn.execute(
            "UPDATE esperas SET status = 'concluida', concluido_em = ? WHERE id = ?",
            (db.agora(), espera["id"]),
        )
    return retomar_execucao(espera, workflow)


def retomar_vencidas(momento: datetime | None = None, limite: int = 50) -> dict[str, int]:
    """Retoma as esperas vencidas (o agendador chama a cada ciclo)."""
    agora = (momento or datetime.now(UTC)).isoformat(timespec="seconds")
    with db.conectar() as conn:
        linhas = conn.execute(
            "SELECT * FROM esperas WHERE status = 'aguardando' AND retomar_em <= ? "
            "ORDER BY retomar_em LIMIT ?",
            (agora, limite),
        ).fetchall()
    contadores = {"retomadas": 0, "sairam": 0, "erros": 0}
    for linha in linhas:
        with db.conectar() as conn:
            reservada = conn.execute(
                "UPDATE esperas SET status = 'retomando' WHERE id = ? AND status = 'aguardando'",
                (linha["id"],),
            ).rowcount
        if not reservada:
            continue
        espera = _da_linha(linha)
        try:
            resultado = retomar(espera)
            if resultado and resultado.get("saiu"):
                contadores["sairam"] += 1
            else:
                contadores["retomadas"] += 1
        except Exception:  # noqa: BLE001 - uma jornada com problema não para as outras
            logger.exception("[jornadas] falha ao retomar %s", espera["id"])
            contadores["erros"] += 1
    return contadores


def cancelar(
    *, espera_id: str | None = None, contato: str | None = None, workflow_id: str | None = None
) -> int:
    """Tira contatos da jornada (por espera, por contato e/ou por fluxo)."""
    if not (espera_id or contato):
        raise ValueError("Informe a espera ou o contato.")
    sql = "SELECT * FROM esperas WHERE status = 'aguardando'"
    parametros: list[Any] = []
    if espera_id:
        sql += " AND id = ?"
        parametros.append(espera_id)
    if contato:
        sql += " AND contato = ?"
        parametros.append(contato.strip().lower())
    if workflow_id:
        sql += " AND workflow_id = ?"
        parametros.append(workflow_id)
    with db.conectar() as conn:
        linhas = conn.execute(sql, parametros).fetchall()
    for linha in linhas:
        _encerrar(_da_linha(linha), "cancelada", "cancelado", "Saída manual da jornada.")
    return len(linhas)
