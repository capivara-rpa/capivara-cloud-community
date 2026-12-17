"""Cloud como SaaS (C12): empresas, planos, limites e cobrança recorrente.

Ligado com ``CAPIVARA_CLOUD_SAAS=true``. Desligado (instalação de um cliente só), nada
aqui bloqueia — o Cloud funciona como antes.

- **Isolamento**: usuário com ``empresa_id`` só vê e executa fluxos, execuções e
  credenciais da própria empresa; a execução de um fluxo só enxerga credenciais da
  empresa dele (``empresa_da_execucao``). Admin sem empresa é o operador da plataforma.
- **Planos e limites**: execuções no mês, fluxos e usuários. Assinatura inadimplente
  bloqueia execuções (o plano grátis continua valendo).
- **Cobrança**: todo mês o agendador gera uma cobrança PIX (PushinPay, credencial em
  ``CAPIVARA_CLOUD_COBRANCA_CREDENCIAL``) por assinatura paga. O webhook só confia no
  aviso depois de consultar a transação na PushinPay; 7 dias sem pagar = inadimplente.
"""

from __future__ import annotations

import calendar
import contextvars
import logging
import os
from datetime import UTC, date, datetime, timedelta
from typing import Any

from . import db

logger = logging.getLogger("capivara.saas")

PLANOS_PADRAO = [
    # id, nome, preço/mês, execuções/mês, fluxos, usuários, ordem
    ("gratis", "Grátis", 0.0, 300, 3, 1, 1),
    ("essencial", "Essencial", 97.0, 5000, 20, 5, 2),
    ("profissional", "Profissional", 297.0, 30000, 100, 15, 3),
    ("empresa", "Empresa", 897.0, None, None, None, 4),
]
DIAS_TOLERANCIA = 7
STATUS = ("ativa", "inadimplente", "cancelada")

empresa_da_execucao: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "empresa_da_execucao", default=None
)


class LimitePlano(Exception):
    """Ação bloqueada pelo plano ou pela situação da assinatura."""


def ativo() -> bool:
    return os.getenv("CAPIVARA_CLOUD_SAAS", "false").strip().lower() in {"1", "true", "sim", "yes"}


def garantir_planos() -> None:
    with db.conectar() as conn:
        for plano in PLANOS_PADRAO:
            conn.execute(
                "INSERT OR IGNORE INTO planos (id, nome, preco_mensal, limite_execucoes, "
                "limite_fluxos, limite_usuarios, ordem) VALUES (?, ?, ?, ?, ?, ?, ?)",
                plano,
            )


def listar_planos() -> list[dict[str, Any]]:
    garantir_planos()
    with db.conectar() as conn:
        linhas = conn.execute("SELECT * FROM planos WHERE ativo = 1 ORDER BY ordem").fetchall()
    return [dict(linha) for linha in linhas]


def atualizar_plano(plano_id: str, dados: dict[str, Any]) -> dict[str, Any] | None:
    campos = {"nome", "preco_mensal", "limite_execucoes", "limite_fluxos", "limite_usuarios"}
    valores = {k: v for k, v in dados.items() if k in campos}
    if not valores:
        raise ValueError("Nada para atualizar.")
    if "preco_mensal" in valores and float(valores["preco_mensal"]) < 0:
        raise ValueError("Preço não pode ser negativo.")
    with db.conectar() as conn:
        for chave, valor in valores.items():
            conn.execute(f"UPDATE planos SET {chave} = ? WHERE id = ?", (valor, plano_id))  # noqa: S608
        linha = conn.execute("SELECT * FROM planos WHERE id = ?", (plano_id,)).fetchone()
    return dict(linha) if linha else None


def _plano(plano_id: str) -> dict[str, Any]:
    garantir_planos()
    with db.conectar() as conn:
        linha = conn.execute("SELECT * FROM planos WHERE id = ?", (plano_id,)).fetchone()
    if not linha:
        raise ValueError(f"Plano desconhecido: {plano_id}")
    return dict(linha)


def obter_assinatura(empresa_id: str) -> dict[str, Any]:
    """Assinatura da empresa (cria no plano grátis na primeira consulta)."""
    garantir_planos()
    with db.conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM assinaturas WHERE empresa_id = ?", (empresa_id,)
        ).fetchone()
        if not linha:
            momento = db.agora()
            conn.execute(
                "INSERT INTO assinaturas (empresa_id, plano_id, status, inicio, atualizado_em) "
                "VALUES (?, 'gratis', 'ativa', ?, ?)",
                (empresa_id, momento, momento),
            )
            linha = conn.execute(
                "SELECT * FROM assinaturas WHERE empresa_id = ?", (empresa_id,)
            ).fetchone()
    return {**dict(linha), "plano": _plano(linha["plano_id"])}


def mudar_plano(empresa_id: str, plano_id: str) -> dict[str, Any]:
    plano = _plano(plano_id)
    obter_assinatura(empresa_id)
    proxima = None
    if plano["preco_mensal"] > 0:
        proxima = date.today().isoformat()  # primeira cobrança já no próximo ciclo do agendador
    with db.conectar() as conn:
        conn.execute(
            "UPDATE assinaturas SET plano_id = ?, status = 'ativa', proxima_cobranca = ?, "
            "atualizado_em = ? WHERE empresa_id = ?",
            (plano_id, proxima, db.agora(), empresa_id),
        )
    return obter_assinatura(empresa_id)


def _inicio_do_mes() -> str:
    hoje = datetime.now(UTC)
    return hoje.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat(
        timespec="seconds"
    )


def uso(empresa_id: str) -> dict[str, Any]:
    assinatura = obter_assinatura(empresa_id)
    with db.conectar() as conn:
        execucoes = conn.execute(
            "SELECT COUNT(*) FROM execucoes WHERE empresa_id = ? AND inicio >= ? "
            "AND COALESCE(simulacao, 0) = 0",
            (empresa_id, _inicio_do_mes()),
        ).fetchone()[0]
        fluxos = conn.execute(
            "SELECT COUNT(*) FROM workflows WHERE empresa_id = ?", (empresa_id,)
        ).fetchone()[0]
        usuarios = conn.execute(
            "SELECT COUNT(*) FROM usuarios WHERE empresa_id = ? AND ativo = 1", (empresa_id,)
        ).fetchone()[0]
        cobrancas = conn.execute(
            "SELECT * FROM cobrancas WHERE empresa_id = ? ORDER BY criado_em DESC LIMIT 12",
            (empresa_id,),
        ).fetchall()
    plano = assinatura["plano"]
    return {
        "assinatura": assinatura,
        "uso": {"execucoes_mes": execucoes, "fluxos": fluxos, "usuarios": usuarios},
        "limites": {
            "execucoes_mes": plano["limite_execucoes"],
            "fluxos": plano["limite_fluxos"],
            "usuarios": plano["limite_usuarios"],
        },
        "cobrancas": [dict(c) for c in cobrancas],
    }


def _bloqueio(empresa_id: str, recurso: str, mensagem: str) -> None:
    dados = uso(empresa_id)
    plano = dados["assinatura"]["plano"]
    if (
        recurso == "execucoes_mes"
        and dados["assinatura"]["status"] != "ativa"
        and plano["preco_mensal"] > 0
    ):
        raise LimitePlano(
            "Assinatura com pagamento pendente: execuções pausadas até a cobrança ser paga."
        )
    limite = dados["limites"][recurso]
    if limite is not None and dados["uso"][recurso] >= limite:
        raise LimitePlano(f"{mensagem} ({limite} no plano {plano['nome']}). Faça upgrade do plano.")


def verificar_limite_execucao(workflow: dict[str, Any]) -> None:
    if ativo() and workflow.get("empresa_id"):
        _bloqueio(workflow["empresa_id"], "execucoes_mes", "Limite de execuções do mês atingido")


def verificar_limite_fluxos(empresa_id: str | None) -> None:
    if ativo() and empresa_id:
        _bloqueio(empresa_id, "fluxos", "Limite de fluxos atingido")


def verificar_limite_usuarios(empresa_id: str | None) -> None:
    if ativo() and empresa_id:
        _bloqueio(empresa_id, "usuarios", "Limite de usuários atingido")


# --------------------------------------------------------------------------- recursos por plano
# Regra (comercial/08): o Grátis vê e simula tudo, mas só ativa o essencial. O nível
# de cada plano é a coluna ``ordem`` (Grátis 1 · Essencial 2 · Profissional 3 · Empresa 4).

NIVEL_ESSENCIAL = 2
NIVEL_PROFISSIONAL = 3

# ~20 modelos genéricos (e-mail, planilha, equipe) liberados no Grátis; os demais são os
# pacotes por setor, a partir do Essencial.
MODELOS_ESSENCIAIS = frozenset(
    {
        "novo-cliente-email",
        "nova-compra-email",
        "pedido-enviado-email",
        "orcamento-sem-resposta-email",
        "conta-a-vencer-email",
        "inadimplencia-email",
        "pagamento-confirmado-email",
        "cobranca-vence-hoje-email",
        "chamado-aberto-email",
        "chamado-resolvido-nps-email",
        "lembrete-horario-email",
        "agendamento-confirmado-email",
        "boas-vindas-lead-email",
        "informativo-mensal-email",
        "lembrete-evento-email",
        "documento-vencendo-email",
        "planilha-para-banco",
        "banco-para-planilha",
        "novo-lead-equipe-slack",
        "erro-sistema-slack",
    }
)

# Conectores pagos: por categoria do catálogo e por tipo de nó (nível mínimo).
CATEGORIAS_PAGAS = {
    "Lojas": NIVEL_ESSENCIAL,
    "SAP": NIVEL_ESSENCIAL,
    "Oracle": NIVEL_ESSENCIAL,
    "TOTVS": NIVEL_ESSENCIAL,
    "CRM": NIVEL_ESSENCIAL,
    "Pagamentos": NIVEL_ESSENCIAL,
    "Jornadas": NIVEL_PROFISSIONAL,
    "Marketing": NIVEL_PROFISSIONAL,
}
TIPOS_PAGOS = {"whatsapp": NIVEL_ESSENCIAL}
_NOME_NIVEL = {NIVEL_ESSENCIAL: "Essencial", NIVEL_PROFISSIONAL: "Profissional"}


def nivel_minimo_do_tipo(tipo: str) -> int:
    from .connectors import CATALOGO_POR_TIPO

    item = CATALOGO_POR_TIPO.get(tipo) or {}
    return max(TIPOS_PAGOS.get(tipo, 1), CATEGORIAS_PAGAS.get(str(item.get("categoria")), 1))


def plano_minimo_do_modelo(id_modelo: str) -> str | None:
    """Nome do plano exigido pelo modelo (``None`` = liberado no Grátis)."""
    return None if id_modelo in MODELOS_ESSENCIAIS else _NOME_NIVEL[NIVEL_ESSENCIAL]


def _nivel_da_empresa(empresa_id: str) -> tuple[int, str]:
    plano = obter_assinatura(empresa_id)["plano"]
    return int(plano.get("ordem") or 1), str(plano.get("nome") or "")


def nivel_da_empresa(empresa_id: str) -> int:
    return _nivel_da_empresa(empresa_id)[0]


def _tipos_do_grafo(grafo: dict[str, Any] | None) -> set[str]:
    try:
        nos = (grafo or {})["drawflow"]["Home"]["data"]
    except (KeyError, TypeError):
        return set()
    tipos = set()
    for bruto in (nos or {}).values():
        if isinstance(bruto, dict):
            tipo = (bruto.get("data") or {}).get("tipo") or bruto.get("name")
            if tipo:
                tipos.add(str(tipo))
    return tipos


def verificar_grafo(empresa_id: str | None, grafo: dict[str, Any] | None) -> None:
    """Barra salvar um fluxo com conector que o plano da empresa não libera."""
    if not (ativo() and empresa_id and grafo):
        return
    nivel, nome = _nivel_da_empresa(empresa_id)
    from .connectors import CATALOGO_POR_TIPO

    for tipo in sorted(_tipos_do_grafo(grafo)):
        minimo = nivel_minimo_do_tipo(tipo)
        if minimo > nivel:
            rotulo = (CATALOGO_POR_TIPO.get(tipo) or {}).get("nome") or tipo
            raise LimitePlano(
                f"O conector {rotulo} está disponível a partir do plano {_NOME_NIVEL[minimo]} "
                f"(seu plano: {nome}). Você pode montar e simular, mas para salvar faça upgrade."
            )


def modelos_liberados(empresa_id: str | None) -> frozenset[str] | None:
    """Modelos que a empresa pode usar (``None`` = todos)."""
    if not (ativo() and empresa_id):
        return None
    nivel, _ = _nivel_da_empresa(empresa_id)
    return None if nivel >= NIVEL_ESSENCIAL else MODELOS_ESSENCIAIS


def verificar_modelo(empresa_id: str | None, id_modelo: str) -> None:
    """Grátis usa só os modelos essenciais; os pacotes por setor são do Essencial."""
    if not (ativo() and empresa_id):
        return
    nivel, nome = _nivel_da_empresa(empresa_id)
    if nivel < NIVEL_ESSENCIAL and id_modelo not in MODELOS_ESSENCIAIS:
        raise LimitePlano(
            f"Este modelo faz parte dos pacotes por setor, disponíveis a partir do plano "
            f"Essencial (seu plano: {nome}). No Grátis você usa os {len(MODELOS_ESSENCIAIS)} "
            "modelos essenciais."
        )


# --------------------------------------------------------------------------- cobrança


def _proximo_mes(dia: date) -> date:
    ano, mes = (dia.year + 1, 1) if dia.month == 12 else (dia.year, dia.month + 1)
    return date(ano, mes, min(dia.day, calendar.monthrange(ano, mes)[1]))


def _criar_cobranca_pix(cobranca: dict[str, Any]) -> dict[str, Any]:
    credencial = os.getenv("CAPIVARA_CLOUD_COBRANCA_CREDENCIAL", "").strip()
    if not credencial:
        return {}
    from .marketing import url_publica
    from .pushinpay import executar_pushinpay

    resposta = executar_pushinpay(
        {
            "acao": "criar_cobranca_pix",
            "credencial": credencial,
            "valor": cobranca["valor"],
            "descricao": f"Capivara Cloud {cobranca['referencia']}",
            "webhook_url": f"{url_publica()}/api/saas/webhook/pushinpay",
        }
    )
    dados = resposta.get("json") or {}
    return {"provedor_id": dados.get("id"), "qr_code": dados.get("qr_code")}


def cobrar_assinaturas(hoje: date | None = None) -> dict[str, int]:
    """Gera as cobranças do mês e marca inadimplência (o agendador chama sempre)."""
    if not ativo():
        return {"geradas": 0, "inadimplentes": 0}
    hoje = hoje or date.today()
    contadores = {"geradas": 0, "inadimplentes": 0}
    with db.conectar() as conn:
        devidas = conn.execute(
            "SELECT a.*, p.preco_mensal FROM assinaturas a JOIN planos p ON p.id = a.plano_id "
            "WHERE a.status != 'cancelada' AND p.preco_mensal > 0 "
            "AND a.proxima_cobranca IS NOT NULL "
            "AND a.proxima_cobranca <= ?",
            (hoje.isoformat(),),
        ).fetchall()
    for assinatura in devidas:
        referencia = assinatura["proxima_cobranca"][:7]
        cobranca = {
            "id": db.novo_id(),
            "empresa_id": assinatura["empresa_id"],
            "plano_id": assinatura["plano_id"],
            "valor": assinatura["preco_mensal"],
            "referencia": referencia,
        }
        with db.conectar() as conn:
            criada = conn.execute(
                "INSERT OR IGNORE INTO cobrancas "
                "(id, empresa_id, plano_id, valor, referencia, criado_em) "
                "VALUES (:id, :empresa_id, :plano_id, :valor, :referencia, :criado_em)",
                {**cobranca, "criado_em": db.agora()},
            ).rowcount
            conn.execute(
                "UPDATE assinaturas SET proxima_cobranca = ?, atualizado_em = ? "
                "WHERE empresa_id = ?",
                (
                    _proximo_mes(date.fromisoformat(assinatura["proxima_cobranca"])).isoformat(),
                    db.agora(),
                    assinatura["empresa_id"],
                ),
            )
        if not criada:
            continue
        contadores["geradas"] += 1
        try:
            pix = _criar_cobranca_pix(cobranca)
        except Exception:  # noqa: BLE001 - a cobrança fica pendente para gerar à mão
            logger.exception("[saas] falha ao gerar PIX da cobrança %s", cobranca["id"])
            pix = {}
        if pix:
            with db.conectar() as conn:
                conn.execute(
                    "UPDATE cobrancas SET provedor_id = ?, qr_code = ? WHERE id = ?",
                    (pix.get("provedor_id"), pix.get("qr_code"), cobranca["id"]),
                )
    limite = (datetime.now(UTC) - timedelta(days=DIAS_TOLERANCIA)).isoformat(timespec="seconds")
    with db.conectar() as conn:
        contadores["inadimplentes"] = conn.execute(
            "UPDATE assinaturas SET status = 'inadimplente', atualizado_em = ? "
            "WHERE status = 'ativa' AND empresa_id IN ("
            "  SELECT empresa_id FROM cobrancas WHERE status = 'pendente' AND criado_em < ?)",
            (db.agora(), limite),
        ).rowcount
    return contadores


def confirmar_pagamento(provedor_id: str, consultar: Any = None) -> dict[str, Any] | None:
    """Marca a cobrança como paga **depois de conferir na PushinPay** (não confia no aviso)."""
    with db.conectar() as conn:
        cobranca = conn.execute(
            "SELECT * FROM cobrancas WHERE provedor_id = ?", (provedor_id,)
        ).fetchone()
    if not cobranca:
        return None
    if cobranca["status"] == "paga":
        return dict(cobranca)
    if consultar is None:
        from .pushinpay import executar_pushinpay

        def consultar(identificador: str) -> bool:
            return bool(
                executar_pushinpay(
                    {
                        "acao": "consultar_transacao",
                        "credencial": os.getenv("CAPIVARA_CLOUD_COBRANCA_CREDENCIAL", ""),
                        "id": identificador,
                    }
                ).get("pago")
            )

    if not consultar(provedor_id):
        return dict(cobranca)
    momento = db.agora()
    with db.conectar() as conn:
        conn.execute(
            "UPDATE cobrancas SET status = 'paga', pago_em = ? WHERE id = ?",
            (momento, cobranca["id"]),
        )
        pendentes = conn.execute(
            "SELECT COUNT(*) FROM cobrancas WHERE empresa_id = ? AND status = 'pendente'",
            (cobranca["empresa_id"],),
        ).fetchone()[0]
        if not pendentes:
            conn.execute(
                "UPDATE assinaturas SET status = 'ativa', atualizado_em = ? WHERE empresa_id = ?",
                (momento, cobranca["empresa_id"]),
            )
    return {**dict(cobranca), "status": "paga", "pago_em": momento}
