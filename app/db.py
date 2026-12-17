from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from .acesso import (
    EMAIL_DBA,
    NOME_DBA,
    PAPEL_ADMIN,
    PAPEL_DBA,
    PERMISSOES,
    PERMISSOES_DBA,
    PERMISSOES_PADRAO,
)
from .config import ADMIN_EMAIL, ADMIN_SENHA, BANCO, PASTA_DADOS, SESSAO_HORAS
from .security import (
    cifrar,
    conferir_senha,
    decifrar,
    gerar_token,
    hash_senha,
    hash_token,
    mascarar,
)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    grafo TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS execucoes (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    workflow_nome TEXT NOT NULL,
    status TEXT NOT NULL,
    gatilho TEXT NOT NULL,
    entrada TEXT NOT NULL DEFAULT '{}',
    inicio TEXT NOT NULL,
    fim TEXT,
    duracao_ms INTEGER,
    erro TEXT
);

CREATE TABLE IF NOT EXISTS passos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    execucao_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    node_nome TEXT NOT NULL,
    tipo TEXT NOT NULL,
    status TEXT NOT NULL,
    inicio TEXT NOT NULL,
    fim TEXT,
    duracao_ms INTEGER,
    entrada TEXT NOT NULL DEFAULT '{}',
    saida TEXT NOT NULL DEFAULT '{}',
    erro TEXT
);

CREATE TABLE IF NOT EXISTS credenciais (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE,
    tipo TEXT NOT NULL,
    dados TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agendamentos (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    workflow_id TEXT NOT NULL,
    tipo TEXT NOT NULL,
    expressao TEXT NOT NULL,
    entrada TEXT NOT NULL DEFAULT '{}',
    ativo INTEGER NOT NULL DEFAULT 1,
    proxima_execucao TEXT NOT NULL,
    ultima_execucao TEXT,
    ultima_execucao_id TEXT,
    ultimo_erro TEXT,
    execucoes INTEGER NOT NULL DEFAULT 0,
    erros INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS congelamentos (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    tipo TEXT NOT NULL,
    data TEXT,
    dia_semana INTEGER,
    hora_inicio TEXT NOT NULL,
    hora_fim TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS empresas (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE,
    criado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usuarios (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    senha_hash TEXT NOT NULL,
    admin INTEGER NOT NULL DEFAULT 0,
    ativo INTEGER NOT NULL DEFAULT 1,
    empresa_id TEXT,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    FOREIGN KEY (empresa_id) REFERENCES empresas(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS papeis (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
    descricao TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS permissoes (
    chave TEXT PRIMARY KEY,
    descricao TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS papel_permissoes (
    papel_id TEXT NOT NULL,
    permissao TEXT NOT NULL,
    PRIMARY KEY (papel_id, permissao),
    FOREIGN KEY (papel_id) REFERENCES papeis(id) ON DELETE CASCADE,
    FOREIGN KEY (permissao) REFERENCES permissoes(chave) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS usuario_papeis (
    usuario_id TEXT NOT NULL,
    papel_id TEXT NOT NULL,
    PRIMARY KEY (usuario_id, papel_id),
    FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE,
    FOREIGN KEY (papel_id) REFERENCES papeis(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sessoes (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    usuario_id TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    expira_em TEXT NOT NULL,
    ultimo_acesso TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS auditoria (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    acao TEXT NOT NULL,
    ator TEXT NOT NULL,
    alvo TEXT NOT NULL DEFAULT '',
    detalhe TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gatilhos (
    workflow_id TEXT PRIMARY KEY,
    no_id TEXT NOT NULL,
    tipo TEXT NOT NULL,
    assinatura TEXT NOT NULL,
    cursor TEXT,
    iniciado INTEGER NOT NULL DEFAULT 0,
    proxima_verificacao TEXT NOT NULL,
    ultima_verificacao TEXT,
    ultimo_erro TEXT,
    disparos INTEGER NOT NULL DEFAULT 0,
    erros INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS gatilhos_vistos (
    workflow_id TEXT NOT NULL,
    chave TEXT NOT NULL,
    valor TEXT NOT NULL,
    visto_em TEXT NOT NULL,
    PRIMARY KEY (workflow_id, chave),
    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS intencoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    texto TEXT NOT NULL,
    confianca TEXT NOT NULL,
    sugestao TEXT,
    pontos REAL,
    criado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_versoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT NOT NULL,
    versao INTEGER NOT NULL,
    nome TEXT NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    grafo TEXT NOT NULL,
    autor TEXT,
    criado_em TEXT NOT NULL,
    UNIQUE (workflow_id, versao)
);

CREATE TABLE IF NOT EXISTS esperas (
    id TEXT PRIMARY KEY,
    execucao_id TEXT NOT NULL,
    workflow_id TEXT NOT NULL,
    no_id TEXT NOT NULL,
    proximo_no TEXT,
    contexto TEXT NOT NULL,
    contato TEXT,
    sair_se_converteu INTEGER NOT NULL DEFAULT 0,
    retomar_em TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'aguardando',
    criado_em TEXT NOT NULL,
    concluido_em TEXT
);

CREATE TABLE IF NOT EXISTS envios (
    id TEXT PRIMARY KEY,
    workflow_id TEXT,
    execucao_id TEXT,
    canal TEXT NOT NULL,
    contato TEXT NOT NULL,
    assunto TEXT,
    provedor_id TEXT,
    status TEXT NOT NULL DEFAULT 'enviado',
    erro TEXT,
    aberturas INTEGER NOT NULL DEFAULT 0,
    cliques INTEGER NOT NULL DEFAULT 0,
    primeira_abertura TEXT,
    primeiro_clique TEXT,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversoes (
    id TEXT PRIMARY KEY,
    contato TEXT NOT NULL,
    valor REAL NOT NULL DEFAULT 0,
    workflow_id TEXT,
    origem TEXT,
    referencia TEXT,
    criado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supressoes (
    canal TEXT NOT NULL,
    contato TEXT NOT NULL,
    motivo TEXT,
    origem TEXT,
    criado_em TEXT NOT NULL,
    PRIMARY KEY (canal, contato)
);

CREATE TABLE IF NOT EXISTS mensagens_recebidas (
    id TEXT PRIMARY KEY,
    canal TEXT NOT NULL,
    de TEXT NOT NULL,
    nome TEXT,
    texto TEXT,
    tipo TEXT,
    recebido_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS configuracoes (
    chave TEXT PRIMARY KEY,
    valor TEXT
);

CREATE TABLE IF NOT EXISTS planos (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    preco_mensal REAL NOT NULL DEFAULT 0,
    limite_execucoes INTEGER,
    limite_fluxos INTEGER,
    limite_usuarios INTEGER,
    ordem INTEGER NOT NULL DEFAULT 0,
    ativo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS assinaturas (
    empresa_id TEXT PRIMARY KEY,
    plano_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ativa',
    inicio TEXT NOT NULL,
    proxima_cobranca TEXT,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cobrancas (
    id TEXT PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    plano_id TEXT NOT NULL,
    valor REAL NOT NULL,
    referencia TEXT NOT NULL,
    provedor_id TEXT,
    qr_code TEXT,
    status TEXT NOT NULL DEFAULT 'pendente',
    criado_em TEXT NOT NULL,
    pago_em TEXT,
    UNIQUE (empresa_id, referencia)
);

CREATE TABLE IF NOT EXISTS eventos_loja (
    entrega TEXT NOT NULL,
    workflow_id TEXT NOT NULL,
    recebido_em TEXT NOT NULL,
    PRIMARY KEY (entrega, workflow_id)
);

CREATE INDEX IF NOT EXISTS idx_esperas_retomar ON esperas(status, retomar_em);
CREATE INDEX IF NOT EXISTS idx_envios_workflow ON envios(workflow_id, criado_em);
CREATE INDEX IF NOT EXISTS idx_envios_provedor ON envios(provedor_id);
CREATE INDEX IF NOT EXISTS idx_conversoes_contato ON conversoes(contato, criado_em);
CREATE INDEX IF NOT EXISTS idx_execucoes_inicio ON execucoes(inicio DESC);
CREATE INDEX IF NOT EXISTS idx_passos_execucao ON passos(execucao_id, id);
CREATE INDEX IF NOT EXISTS idx_agendamentos_proxima ON agendamentos(ativo, proxima_execucao);
CREATE INDEX IF NOT EXISTS idx_congelamentos_ativo ON congelamentos(ativo);
CREATE INDEX IF NOT EXISTS idx_sessoes_token ON sessoes(token_hash);
CREATE INDEX IF NOT EXISTS idx_auditoria_criado ON auditoria(criado_em DESC);
"""


def agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def novo_id() -> str:
    return uuid.uuid4().hex[:12]


@contextmanager
def conectar() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(BANCO, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()
    finally:
        conn.close()


# Colunas novas em tabelas antigas (migração leve: PRAGMA table_info + ALTER TABLE).
_COLUNAS_EXTRA: dict[str, list[tuple[str, str]]] = {
    "execucoes": [
        ("simulacao", "INTEGER NOT NULL DEFAULT 0"),
        ("reprocessada_de", "TEXT"),
        ("empresa_id", "TEXT"),
    ],
    "workflows": [("empresa_id", "TEXT"), ("versao", "INTEGER NOT NULL DEFAULT 1")],
    "credenciais": [("empresa_id", "TEXT")],
}


def _migrar(conn: sqlite3.Connection) -> None:
    for tabela, colunas in _COLUNAS_EXTRA.items():
        existentes = {linha[1] for linha in conn.execute(f"PRAGMA table_info({tabela})")}
        for nome, definicao in colunas:
            if nome not in existentes:
                conn.execute(f"ALTER TABLE {tabela} ADD COLUMN {nome} {definicao}")


def iniciar_banco() -> None:
    with conectar() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(ESQUEMA)
        _migrar(conn)
    garantir_acessos_padrao()
    garantir_exemplos()


def _coluna(linha: sqlite3.Row, nome: str, padrao: Any = None) -> Any:
    """Valor da coluna, ou ``padrao`` se ela ainda não existir (banco antigo)."""
    return linha[nome] if nome in linha.keys() else padrao  # noqa: SIM118 - Row: `in` olha valores


def _json(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False, separators=(",", ":"))


def _carregar_json(valor: str | None, padrao: Any = None) -> Any:
    if not valor:
        return padrao
    try:
        return json.loads(valor)
    except json.JSONDecodeError:
        return padrao


def _workflow_da_linha(linha: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": linha["id"],
        "nome": linha["nome"],
        "descricao": linha["descricao"],
        "grafo": _carregar_json(linha["grafo"], {}),
        "ativo": bool(linha["ativo"]),
        "criado_em": linha["criado_em"],
        "atualizado_em": linha["atualizado_em"],
        "versao": _coluna(linha, "versao", 1),
        "empresa_id": _coluna(linha, "empresa_id", None),
    }


def criar_workflow(
    nome: str,
    descricao: str,
    grafo: dict[str, Any],
    ativo: bool = True,
    *,
    empresa_id: str | None = None,
    autor: str | None = None,
) -> dict[str, Any]:
    id_workflow = novo_id()
    momento = agora()
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO workflows
                (id, nome, descricao, grafo, ativo, criado_em, atualizado_em, empresa_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (id_workflow, nome, descricao, _json(grafo), int(ativo), momento, momento, empresa_id),
        )
        _salvar_versao(conn, id_workflow, autor)
        linha = conn.execute(
            "SELECT * FROM workflows WHERE id = ?", (id_workflow,)
        ).fetchone()
    return _workflow_da_linha(linha)


def listar_workflows(empresa_id: str | None = None) -> list[dict[str, Any]]:
    """Todos os fluxos, ou só os de uma empresa (isolamento do modo SaaS)."""
    with conectar() as conn:
        if empresa_id:
            linhas = conn.execute(
                "SELECT * FROM workflows WHERE empresa_id = ? ORDER BY atualizado_em DESC",
                (empresa_id,),
            ).fetchall()
        else:
            linhas = conn.execute(
                "SELECT * FROM workflows ORDER BY atualizado_em DESC"
            ).fetchall()
    return [_workflow_da_linha(linha) for linha in linhas]


def obter_workflow(id_workflow: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM workflows WHERE id = ?", (id_workflow,)
        ).fetchone()
    return _workflow_da_linha(linha) if linha else None


def atualizar_workflow(
    id_workflow: str,
    *,
    nome: str | None = None,
    descricao: str | None = None,
    grafo: dict[str, Any] | None = None,
    ativo: bool | None = None,
    autor: str | None = None,
) -> dict[str, Any] | None:
    atual = obter_workflow(id_workflow)
    if not atual:
        return None
    momento = agora()
    mudou_conteudo = (
        (grafo is not None and _json(grafo) != _json(atual["grafo"]))
        or (nome is not None and nome != atual["nome"])
        or (descricao is not None and descricao != atual["descricao"])
    )
    with conectar() as conn:
        conn.execute(
            """
            UPDATE workflows
               SET nome = ?, descricao = ?, grafo = ?, ativo = ?, atualizado_em = ?
             WHERE id = ?
            """,
            (
                nome if nome is not None else atual["nome"],
                descricao if descricao is not None else atual["descricao"],
                _json(grafo) if grafo is not None else _json(atual["grafo"]),
                int(ativo if ativo is not None else atual["ativo"]),
                momento,
                id_workflow,
            ),
        )
        if mudou_conteudo:
            _salvar_versao(conn, id_workflow, autor)
    return obter_workflow(id_workflow)


def _salvar_versao(conn: sqlite3.Connection, workflow_id: str, autor: str | None) -> int:
    linha = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
    ultima = conn.execute(
        "SELECT COALESCE(MAX(versao), 0) FROM workflow_versoes WHERE workflow_id = ?",
        (workflow_id,),
    ).fetchone()[0]
    versao = int(ultima) + 1
    conn.execute(
        """
        INSERT INTO workflow_versoes (workflow_id, versao, nome, descricao, grafo, autor, criado_em)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (workflow_id, versao, linha["nome"], linha["descricao"], linha["grafo"], autor, agora()),
    )
    conn.execute("UPDATE workflows SET versao = ? WHERE id = ?", (versao, workflow_id))
    return versao


def listar_versoes(workflow_id: str) -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute(
            "SELECT * FROM workflow_versoes WHERE workflow_id = ? ORDER BY versao DESC LIMIT 100",
            (workflow_id,),
        ).fetchall()
    return [
        {
            "versao": linha["versao"],
            "nome": linha["nome"],
            "autor": linha["autor"],
            "criado_em": linha["criado_em"],
            "nos": len(((_carregar_json(linha["grafo"], {}) or {}).get("drawflow") or {})
                       .get("Home", {}).get("data", {}) or {}),
        }
        for linha in linhas
    ]


def obter_versao(workflow_id: str, versao: int) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM workflow_versoes WHERE workflow_id = ? AND versao = ?",
            (workflow_id, versao),
        ).fetchone()
    if not linha:
        return None
    return {
        "versao": linha["versao"],
        "nome": linha["nome"],
        "descricao": linha["descricao"],
        "grafo": _carregar_json(linha["grafo"], {}),
        "autor": linha["autor"],
        "criado_em": linha["criado_em"],
    }


def apagar_workflow(id_workflow: str) -> bool:
    with conectar() as conn:
        cursor = conn.execute("DELETE FROM workflows WHERE id = ?", (id_workflow,))
    return cursor.rowcount > 0


def criar_execucao(
    workflow_id: str,
    workflow_nome: str,
    gatilho: str,
    entrada: dict[str, Any],
    *,
    simulacao: bool = False,
    reprocessada_de: str | None = None,
    empresa_id: str | None = None,
) -> dict[str, Any]:
    id_execucao = novo_id()
    momento = agora()
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO execucoes
                (id, workflow_id, workflow_nome, status, gatilho, entrada, inicio,
                 simulacao, reprocessada_de, empresa_id)
            VALUES (?, ?, ?, 'executando', ?, ?, ?, ?, ?, ?)
            """,
            (id_execucao, workflow_id, workflow_nome, gatilho, _json(entrada), momento,
             int(simulacao), reprocessada_de, empresa_id),
        )
    return {
        "id": id_execucao,
        "workflow_id": workflow_id,
        "workflow_nome": workflow_nome,
        "status": "executando",
        "gatilho": gatilho,
        "entrada": entrada,
        "inicio": momento,
        "fim": None,
        "duracao_ms": None,
        "erro": None,
        "simulacao": simulacao,
        "reprocessada_de": reprocessada_de,
    }


def marcar_execucao(id_execucao: str, status: str) -> None:
    with conectar() as conn:
        conn.execute("UPDATE execucoes SET status = ? WHERE id = ?", (status, id_execucao))


def finalizar_execucao(
    id_execucao: str,
    status: str,
    erro: str | None = None,
    duracao_ms: int | None = None,
) -> None:
    with conectar() as conn:
        conn.execute(
            """
            UPDATE execucoes
               SET status = ?, fim = ?, duracao_ms = ?, erro = ?
             WHERE id = ?
            """,
            (status, agora(), duracao_ms, erro, id_execucao),
        )


def registrar_passo(
    execucao_id: str,
    *,
    node_id: str,
    node_nome: str,
    tipo: str,
    status: str,
    inicio: str,
    fim: str | None,
    duracao_ms: int | None,
    entrada: Any,
    saida: Any,
    erro: str | None = None,
) -> None:
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO passos
                (execucao_id, node_id, node_nome, tipo, status, inicio, fim,
                 duracao_ms, entrada, saida, erro)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                execucao_id,
                node_id,
                node_nome,
                tipo,
                status,
                inicio,
                fim,
                duracao_ms,
                _json(entrada),
                _json(saida),
                erro,
            ),
        )


def _execucao_da_linha(linha: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": linha["id"],
        "workflow_id": linha["workflow_id"],
        "workflow_nome": linha["workflow_nome"],
        "status": linha["status"],
        "gatilho": linha["gatilho"],
        "entrada": _carregar_json(linha["entrada"], {}),
        "inicio": linha["inicio"],
        "fim": linha["fim"],
        "duracao_ms": linha["duracao_ms"],
        "erro": linha["erro"],
        "simulacao": bool(_coluna(linha, "simulacao", 0)),
        "empresa_id": _coluna(linha, "empresa_id", None),
        "reprocessada_de": _coluna(linha, "reprocessada_de", None),
    }


def listar_execucoes(limite: int = 50, empresa_id: str | None = None) -> list[dict[str, Any]]:
    with conectar() as conn:
        if empresa_id:
            linhas = conn.execute(
                "SELECT * FROM execucoes WHERE empresa_id = ? ORDER BY inicio DESC LIMIT ?",
                (empresa_id, limite),
            ).fetchall()
        else:
            linhas = conn.execute(
                "SELECT * FROM execucoes ORDER BY inicio DESC LIMIT ?", (limite,)
            ).fetchall()
    return [_execucao_da_linha(linha) for linha in linhas]


def obter_execucao(id_execucao: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM execucoes WHERE id = ?", (id_execucao,)
        ).fetchone()
        if not linha:
            return None
        passos = conn.execute(
            "SELECT * FROM passos WHERE execucao_id = ? ORDER BY id", (id_execucao,)
        ).fetchall()
    execucao = _execucao_da_linha(linha)
    execucao["passos"] = [
        {
            "id": passo["id"],
            "node_id": passo["node_id"],
            "node_nome": passo["node_nome"],
            "tipo": passo["tipo"],
            "status": passo["status"],
            "inicio": passo["inicio"],
            "fim": passo["fim"],
            "duracao_ms": passo["duracao_ms"],
            "entrada": _carregar_json(passo["entrada"], {}),
            "saida": _carregar_json(passo["saida"], {}),
            "erro": passo["erro"],
        }
        for passo in passos
    ]
    return execucao


def criar_credencial(
    nome: str, tipo: str, dados: dict[str, Any], *, empresa_id: str | None = None
) -> dict[str, Any]:
    id_credencial = novo_id()
    momento = agora()
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO credenciais (id, nome, tipo, dados, criado_em, atualizado_em, empresa_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (id_credencial, nome, tipo, cifrar(dados), momento, momento, empresa_id),
        )
    return {
        "id": id_credencial,
        "nome": nome,
        "tipo": tipo,
        "dados": mascarar(dados),
        "criado_em": momento,
        "atualizado_em": momento,
    }


def listar_credenciais(empresa_id: str | None = None) -> list[dict[str, Any]]:
    with conectar() as conn:
        if empresa_id:
            linhas = conn.execute(
                "SELECT * FROM credenciais WHERE empresa_id = ? ORDER BY nome COLLATE NOCASE",
                (empresa_id,),
            ).fetchall()
        else:
            linhas = conn.execute(
                "SELECT * FROM credenciais ORDER BY nome COLLATE NOCASE"
            ).fetchall()
    saida: list[dict[str, Any]] = []
    for linha in linhas:
        try:
            dados = decifrar(linha["dados"])
        except ValueError:
            dados = {}
        saida.append(
            {
                "id": linha["id"],
                "nome": linha["nome"],
                "tipo": linha["tipo"],
                "dados": mascarar(dados),
                "criado_em": linha["criado_em"],
                "atualizado_em": linha["atualizado_em"],
            }
        )
    return saida


def obter_credencial(nome: str, *, mascarar_dados: bool = True) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM credenciais WHERE nome = ?", (nome,)
        ).fetchone()
    if not linha:
        return None
    try:
        dados = decifrar(linha["dados"])
    except ValueError:
        dados = {}
    return {
        "id": linha["id"],
        "nome": linha["nome"],
        "tipo": linha["tipo"],
        "dados": mascarar(dados) if mascarar_dados else dados,
        "criado_em": linha["criado_em"],
        "atualizado_em": linha["atualizado_em"],
        "empresa_id": _coluna(linha, "empresa_id", None),
    }


def atualizar_dados_credencial(nome: str, dados: dict[str, Any]) -> bool:
    """Grava novos dados (cifrados) numa credencial existente, ex.: tokens do OAuth."""
    with conectar() as conn:
        cursor = conn.execute(
            "UPDATE credenciais SET dados = ?, atualizado_em = ? WHERE nome = ?",
            (cifrar(dados), agora(), nome),
        )
    return cursor.rowcount > 0


def apagar_credencial(id_credencial: str, empresa_id: str | None = None) -> bool:
    with conectar() as conn:
        if empresa_id:
            cursor = conn.execute(
                "DELETE FROM credenciais WHERE id = ? AND empresa_id = ?",
                (id_credencial, empresa_id),
            )
        else:
            cursor = conn.execute(
                "DELETE FROM credenciais WHERE id = ?", (id_credencial,)
            )
    return cursor.rowcount > 0


_AGENDAMENTO_SELECT = """
SELECT a.*, COALESCE(w.nome, '') AS workflow_nome
  FROM agendamentos a
  LEFT JOIN workflows w ON w.id = a.workflow_id
"""


def _agendamento_da_linha(linha: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": linha["id"],
        "nome": linha["nome"],
        "workflow_id": linha["workflow_id"],
        "workflow_nome": linha["workflow_nome"],
        "tipo": linha["tipo"],
        "expressao": linha["expressao"],
        "entrada": _carregar_json(linha["entrada"], {}),
        "ativo": bool(linha["ativo"]),
        "proxima_execucao": linha["proxima_execucao"],
        "ultima_execucao": linha["ultima_execucao"],
        "ultima_execucao_id": linha["ultima_execucao_id"],
        "ultimo_erro": linha["ultimo_erro"],
        "execucoes": linha["execucoes"],
        "erros": linha["erros"],
        "criado_em": linha["criado_em"],
        "atualizado_em": linha["atualizado_em"],
    }


def criar_agendamento(
    nome: str,
    workflow_id: str,
    tipo: str,
    expressao: str,
    proxima_execucao: str,
    entrada: dict[str, Any] | None = None,
    ativo: bool = True,
) -> dict[str, Any]:
    id_agendamento = novo_id()
    momento = agora()
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO agendamentos
                (id, nome, workflow_id, tipo, expressao, entrada, ativo,
                 proxima_execucao, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                id_agendamento,
                nome,
                workflow_id,
                tipo,
                expressao,
                _json(entrada or {}),
                int(ativo),
                proxima_execucao,
                momento,
                momento,
            ),
        )
    return obter_agendamento(id_agendamento)


def listar_agendamentos() -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute(
            f"{_AGENDAMENTO_SELECT} ORDER BY a.proxima_execucao"
        ).fetchall()
    return [_agendamento_da_linha(linha) for linha in linhas]


def obter_agendamento(id_agendamento: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            f"{_AGENDAMENTO_SELECT} WHERE a.id = ?", (id_agendamento,)
        ).fetchone()
    return _agendamento_da_linha(linha) if linha else None


def atualizar_agendamento(
    id_agendamento: str,
    *,
    nome: str | None = None,
    tipo: str | None = None,
    expressao: str | None = None,
    entrada: dict[str, Any] | None = None,
    ativo: bool | None = None,
    proxima_execucao: str | None = None,
) -> dict[str, Any] | None:
    atual = obter_agendamento(id_agendamento)
    if not atual:
        return None
    with conectar() as conn:
        conn.execute(
            """
            UPDATE agendamentos
               SET nome = ?, tipo = ?, expressao = ?, entrada = ?, ativo = ?,
                   proxima_execucao = ?, atualizado_em = ?
             WHERE id = ?
            """,
            (
                nome if nome is not None else atual["nome"],
                tipo if tipo is not None else atual["tipo"],
                expressao if expressao is not None else atual["expressao"],
                _json(entrada) if entrada is not None else _json(atual["entrada"]),
                int(ativo if ativo is not None else atual["ativo"]),
                proxima_execucao or atual["proxima_execucao"],
                agora(),
                id_agendamento,
            ),
        )
    return obter_agendamento(id_agendamento)


def apagar_agendamento(id_agendamento: str) -> bool:
    with conectar() as conn:
        cursor = conn.execute(
            "DELETE FROM agendamentos WHERE id = ?", (id_agendamento,)
        )
    return cursor.rowcount > 0


def listar_agendamentos_devidos(momento: str, limite: int = 50) -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute(
            f"{_AGENDAMENTO_SELECT} "
            "WHERE a.ativo = 1 AND a.proxima_execucao <= ? "
            "ORDER BY a.proxima_execucao LIMIT ?",
            (momento, limite),
        ).fetchall()
    return [_agendamento_da_linha(linha) for linha in linhas]


def reservar_agendamento(
    id_agendamento: str,
    proxima_anterior: str,
    proxima_seguinte: str,
    executado_em: str,
) -> bool:
    with conectar() as conn:
        cursor = conn.execute(
            """
            UPDATE agendamentos
               SET proxima_execucao = ?, ultima_execucao = ?, ultimo_erro = NULL
             WHERE id = ? AND proxima_execucao = ? AND ativo = 1
            """,
            (proxima_seguinte, executado_em, id_agendamento, proxima_anterior),
        )
    return cursor.rowcount > 0


def registrar_resultado_agendamento(
    id_agendamento: str,
    *,
    sucesso: bool,
    erro: str | None = None,
    execucao_id: str | None = None,
) -> None:
    with conectar() as conn:
        conn.execute(
            """
            UPDATE agendamentos
               SET ultimo_erro = ?, execucoes = execucoes + 1,
                   erros = erros + ?, ultima_execucao_id = COALESCE(?, ultima_execucao_id),
                   atualizado_em = ?
             WHERE id = ?
            """,
            (
                None if sucesso else (erro or "Erro desconhecido."),
                int(not sucesso),
                execucao_id,
                agora(),
                id_agendamento,
            ),
        )


def pular_agendamento(
    id_agendamento: str,
    proxima_anterior: str,
    proxima_seguinte: str,
) -> bool:
    """Reagenda sem marcar execução (usado em janelas de congelamento)."""
    with conectar() as conn:
        cursor = conn.execute(
            """
            UPDATE agendamentos
               SET proxima_execucao = ?, atualizado_em = ?
             WHERE id = ? AND proxima_execucao = ? AND ativo = 1
            """,
            (proxima_seguinte, agora(), id_agendamento, proxima_anterior),
        )
    return cursor.rowcount > 0


def _congelamento_da_linha(linha: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": linha["id"],
        "nome": linha["nome"],
        "tipo": linha["tipo"],
        "data": linha["data"],
        "dia_semana": linha["dia_semana"],
        "hora_inicio": linha["hora_inicio"],
        "hora_fim": linha["hora_fim"],
        "ativo": bool(linha["ativo"]),
        "criado_em": linha["criado_em"],
    }


def criar_congelamento(
    nome: str,
    tipo: str,
    hora_inicio: str,
    hora_fim: str,
    data: str | None = None,
    dia_semana: int | None = None,
    ativo: bool = True,
) -> dict[str, Any]:
    id_congelamento = novo_id()
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO congelamentos
                (id, nome, tipo, data, dia_semana, hora_inicio, hora_fim, ativo, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                id_congelamento,
                nome,
                tipo,
                data,
                dia_semana,
                hora_inicio,
                hora_fim,
                int(ativo),
                agora(),
            ),
        )
    return obter_congelamento(id_congelamento)


def listar_congelamentos(apenas_ativos: bool = False) -> list[dict[str, Any]]:
    filtro = " WHERE ativo = 1" if apenas_ativos else ""
    with conectar() as conn:
        linhas = conn.execute(
            f"SELECT * FROM congelamentos{filtro} ORDER BY criado_em DESC"
        ).fetchall()
    return [_congelamento_da_linha(linha) for linha in linhas]


def obter_congelamento(id_congelamento: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM congelamentos WHERE id = ?", (id_congelamento,)
        ).fetchone()
    return _congelamento_da_linha(linha) if linha else None


def atualizar_congelamento_ativo(id_congelamento: str, ativo: bool) -> dict[str, Any] | None:
    with conectar() as conn:
        conn.execute(
            "UPDATE congelamentos SET ativo = ? WHERE id = ?",
            (int(ativo), id_congelamento),
        )
    return obter_congelamento(id_congelamento)


def apagar_congelamento(id_congelamento: str) -> bool:
    with conectar() as conn:
        cursor = conn.execute(
            "DELETE FROM congelamentos WHERE id = ?", (id_congelamento,)
        )
    return cursor.rowcount > 0


def _gatilho_da_linha(linha: sqlite3.Row) -> dict[str, Any]:
    return {
        "workflow_id": linha["workflow_id"],
        "no_id": linha["no_id"],
        "tipo": linha["tipo"],
        "assinatura": linha["assinatura"],
        "cursor": _carregar_json(linha["cursor"], None),
        "iniciado": bool(linha["iniciado"]),
        "proxima_verificacao": linha["proxima_verificacao"],
        "ultima_verificacao": linha["ultima_verificacao"],
        "ultimo_erro": linha["ultimo_erro"],
        "disparos": linha["disparos"],
        "erros": linha["erros"],
    }


def obter_gatilho(workflow_id: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM gatilhos WHERE workflow_id = ?", (workflow_id,)
        ).fetchone()
    return _gatilho_da_linha(linha) if linha else None


def listar_gatilhos() -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute("SELECT * FROM gatilhos").fetchall()
    return [_gatilho_da_linha(linha) for linha in linhas]


def sincronizar_gatilho(
    workflow_id: str,
    no_id: str,
    tipo: str,
    assinatura: str,
    proxima: str,
) -> dict[str, Any]:
    """Cria o estado do gatilho ou recomeça do zero se a configuração mudou."""
    with conectar() as conn:
        atual = conn.execute(
            "SELECT assinatura FROM gatilhos WHERE workflow_id = ?", (workflow_id,)
        ).fetchone()
        if atual is None:
            conn.execute(
                """
                INSERT INTO gatilhos (workflow_id, no_id, tipo, assinatura, proxima_verificacao)
                VALUES (?, ?, ?, ?, ?)
                """,
                (workflow_id, no_id, tipo, assinatura, proxima),
            )
        elif atual["assinatura"] != assinatura:
            conn.execute(
                """
                UPDATE gatilhos
                   SET no_id = ?, tipo = ?, assinatura = ?, cursor = NULL, iniciado = 0,
                       proxima_verificacao = ?, ultimo_erro = NULL
                 WHERE workflow_id = ?
                """,
                (no_id, tipo, assinatura, proxima, workflow_id),
            )
            conn.execute("DELETE FROM gatilhos_vistos WHERE workflow_id = ?", (workflow_id,))
    return obter_gatilho(workflow_id) or {}


def reservar_gatilho(workflow_id: str, proxima_anterior: str, proxima_seguinte: str) -> bool:
    with conectar() as conn:
        cursor = conn.execute(
            """
            UPDATE gatilhos SET proxima_verificacao = ?, ultima_verificacao = ?
             WHERE workflow_id = ? AND proxima_verificacao = ?
            """,
            (proxima_seguinte, agora(), workflow_id, proxima_anterior),
        )
    return cursor.rowcount > 0


def salvar_cursor_gatilho(workflow_id: str, cursor_valor: Any) -> None:
    with conectar() as conn:
        conn.execute(
            "UPDATE gatilhos SET cursor = ?, iniciado = 1 WHERE workflow_id = ?",
            (_json(cursor_valor), workflow_id),
        )


def registrar_verificacao_gatilho(
    workflow_id: str, *, disparos: int = 0, erros: int = 0, erro: str | None = None
) -> None:
    with conectar() as conn:
        conn.execute(
            """
            UPDATE gatilhos
               SET disparos = disparos + ?, erros = erros + ?, ultimo_erro = ?,
                   ultima_verificacao = ?
             WHERE workflow_id = ?
            """,
            (disparos, erros, erro, agora(), workflow_id),
        )


def reiniciar_gatilho(workflow_id: str, proxima: str) -> bool:
    with conectar() as conn:
        cursor = conn.execute(
            """
            UPDATE gatilhos
               SET cursor = NULL, iniciado = 0, ultimo_erro = NULL, proxima_verificacao = ?
             WHERE workflow_id = ?
            """,
            (proxima, workflow_id),
        )
        conn.execute("DELETE FROM gatilhos_vistos WHERE workflow_id = ?", (workflow_id,))
    return cursor.rowcount > 0


def apagar_gatilho(workflow_id: str) -> None:
    with conectar() as conn:
        conn.execute("DELETE FROM gatilhos WHERE workflow_id = ?", (workflow_id,))
        conn.execute("DELETE FROM gatilhos_vistos WHERE workflow_id = ?", (workflow_id,))


def vistos_do_gatilho(workflow_id: str, chaves: list[str]) -> dict[str, str]:
    if not chaves:
        return {}
    resultado: dict[str, str] = {}
    with conectar() as conn:
        for inicio in range(0, len(chaves), 500):
            lote = chaves[inicio : inicio + 500]
            marcas = ",".join("?" for _ in lote)
            for linha in conn.execute(
                f"SELECT chave, valor FROM gatilhos_vistos "
                f"WHERE workflow_id = ? AND chave IN ({marcas})",
                (workflow_id, *lote),
            ):
                resultado[linha["chave"]] = linha["valor"]
    return resultado


def marcar_vistos_gatilho(workflow_id: str, pares: list[tuple[str, str]]) -> None:
    if not pares:
        return
    momento = agora()
    with conectar() as conn:
        conn.executemany(
            """
            INSERT INTO gatilhos_vistos (workflow_id, chave, valor, visto_em)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(workflow_id, chave) DO UPDATE SET valor = excluded.valor,
                                                         visto_em = excluded.visto_em
            """,
            [(workflow_id, chave, valor, momento) for chave, valor in pares],
        )


def registrar_intencao(
    texto: str, confianca: str, sugestao: str | None, pontos: float | None
) -> None:
    """Guarda o que as pessoas descrevem: as frases não entendidas viram fichas novas."""
    with conectar() as conn:
        conn.execute(
            "INSERT INTO intencoes (texto, confianca, sugestao, pontos, criado_em) "
            "VALUES (?, ?, ?, ?, ?)",
            (texto[:500], confianca, sugestao, pontos, agora()),
        )


def listar_intencoes(limite: int = 100, confianca: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM intencoes"
    parametros: list[Any] = []
    if confianca:
        sql += " WHERE confianca = ?"
        parametros.append(confianca)
    sql += " ORDER BY id DESC LIMIT ?"
    parametros.append(limite)
    with conectar() as conn:
        return [dict(linha) for linha in conn.execute(sql, parametros).fetchall()]


def estatisticas() -> dict[str, Any]:
    with conectar() as conn:
        workflows = conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
        execucoes = conn.execute("SELECT COUNT(*) FROM execucoes").fetchone()[0]
        concluidas = conn.execute(
            "SELECT COUNT(*) FROM execucoes WHERE status = 'concluido'"
        ).fetchone()[0]
        erros = conn.execute(
            "SELECT COUNT(*) FROM execucoes WHERE status = 'erro'"
        ).fetchone()[0]
        credenciais = conn.execute("SELECT COUNT(*) FROM credenciais").fetchone()[0]
        agendamentos = conn.execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0]
        agendamentos_ativos = conn.execute(
            "SELECT COUNT(*) FROM agendamentos WHERE ativo = 1"
        ).fetchone()[0]
        congelamentos = conn.execute("SELECT COUNT(*) FROM congelamentos").fetchone()[0]
        congelamentos_ativos = conn.execute(
            "SELECT COUNT(*) FROM congelamentos WHERE ativo = 1"
        ).fetchone()[0]
        ultimas = conn.execute(
            "SELECT * FROM execucoes ORDER BY inicio DESC LIMIT 6"
        ).fetchall()
    return {
        "workflows": workflows,
        "execucoes": execucoes,
        "concluidas": concluidas,
        "erros": erros,
        "credenciais": credenciais,
        "agendamentos": agendamentos,
        "agendamentos_ativos": agendamentos_ativos,
        "congelamentos": congelamentos,
        "congelamentos_ativos": congelamentos_ativos,
        "taxa_sucesso": round((concluidas / execucoes) * 100, 1) if execucoes else 0.0,
        "ultimas": [_execucao_da_linha(linha) for linha in ultimas],
    }


def garantir_exemplos() -> None:
    from .exemplos import GRAFOS_EXEMPLO

    with conectar() as conn:
        total = conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
    if total:
        return
    for exemplo in GRAFOS_EXEMPLO:
        criar_workflow(
            nome=exemplo["nome"],
            descricao=exemplo["descricao"],
            grafo=exemplo["grafo"],
            ativo=True,
        )


def garantir_acessos_padrao() -> None:
    momento = agora()
    with conectar() as conn:
        for chave, descricao in PERMISSOES.items():
            conn.execute(
                "INSERT OR IGNORE INTO permissoes (chave, descricao) VALUES (?, ?)",
                (chave, descricao),
            )
        conn.execute(
            "INSERT OR IGNORE INTO papeis (id, nome, descricao, criado_em) VALUES (?, ?, ?, ?)",
            (PAPEL_ADMIN, PAPEL_ADMIN, "Acesso total", momento),
        )
        for permissao in PERMISSOES_PADRAO:
            conn.execute(
                "INSERT OR IGNORE INTO papel_permissoes (papel_id, permissao) VALUES (?, ?)",
                (PAPEL_ADMIN, permissao),
            )
        admin = conn.execute(
            "SELECT id FROM usuarios WHERE email = ? COLLATE NOCASE", (ADMIN_EMAIL,)
        ).fetchone()
        if not admin:
            admin_id = novo_id()
            conn.execute(
                """
                INSERT INTO usuarios
                    (id, nome, email, senha_hash, admin, ativo, criado_em, atualizado_em)
                VALUES (?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (
                    admin_id,
                    "Administrador",
                    ADMIN_EMAIL,
                    hash_senha(ADMIN_SENHA),
                    momento,
                    momento,
                ),
            )
        else:
            admin_id = admin["id"]
        conn.execute(
            "INSERT OR IGNORE INTO usuario_papeis (usuario_id, papel_id) VALUES (?, ?)",
            (admin_id, PAPEL_ADMIN),
        )
    _garantir_dba()


def _garantir_dba() -> None:
    """Papel e usuário "Administrador DBA": quem pode apagar dados em Minhas bases.

    Só na primeira vez, para não desfazer o que o administrador mudar depois. A senha é
    sorteada e fica em ``dba_inicial.txt`` (só o dono do arquivo lê), como na Lagoa.
    """
    from . import saas

    with conectar() as conn:
        criado = conn.execute(
            "INSERT OR IGNORE INTO papeis (id, nome, descricao, criado_em) VALUES (?, ?, ?, ?)",
            (PAPEL_DBA, NOME_DBA, "Cuida das tabelas de Minhas bases e pode apagar", agora()),
        ).rowcount
        if not criado:
            return
        conn.executemany(
            "INSERT OR IGNORE INTO papel_permissoes (papel_id, permissao) VALUES (?, ?)",
            [(PAPEL_DBA, permissao) for permissao in PERMISSOES_DBA],
        )
        existe = conn.execute(
            "SELECT 1 FROM usuarios WHERE email = ? COLLATE NOCASE", (EMAIL_DBA,)
        ).fetchone()
    # No SaaS, usuário sem empresa é o operador da plataforma: ali só o papel é criado.
    if existe or saas.ativo():
        return
    senha = gerar_token()[:20]
    arquivo = PASTA_DADOS / "dba_inicial.txt"
    descritor = os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descritor, "w", encoding="utf-8") as saida:
        saida.write(
            f"Usuário: {EMAIL_DBA}\nSenha: {senha}\n\n"
            "Troque a senha em Acessos e apague este arquivo.\n"
        )
    criar_usuario(NOME_DBA, EMAIL_DBA, senha, papeis=[PAPEL_DBA])


def _permissoes_do_usuario(conn: sqlite3.Connection, usuario_id: str) -> list[str]:
    linhas = conn.execute(
        """
        SELECT DISTINCT pp.permissao
          FROM usuario_papeis up
          JOIN papel_permissoes pp ON pp.papel_id = up.papel_id
         WHERE up.usuario_id = ?
         ORDER BY pp.permissao
        """,
        (usuario_id,),
    ).fetchall()
    return [linha["permissao"] for linha in linhas]


def _papeis_do_usuario(conn: sqlite3.Connection, usuario_id: str) -> list[str]:
    linhas = conn.execute(
        """
        SELECT p.nome
          FROM usuario_papeis up
          JOIN papeis p ON p.id = up.papel_id
         WHERE up.usuario_id = ?
         ORDER BY p.nome
        """,
        (usuario_id,),
    ).fetchall()
    return [linha["nome"] for linha in linhas]


def _usuario_da_linha(
    linha: sqlite3.Row, permissoes: list[str], papeis: list[str]
) -> dict[str, Any]:
    admin = bool(linha["admin"])
    return {
        "id": linha["id"],
        "nome": linha["nome"],
        "email": linha["email"],
        "admin": admin,
        "ativo": bool(linha["ativo"]),
        "empresa_id": linha["empresa_id"],
        "papeis": papeis,
        "permissoes": PERMISSOES_PADRAO if admin else permissoes,
        "criado_em": linha["criado_em"],
        "atualizado_em": linha["atualizado_em"],
    }


def obter_usuario(usuario_id: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM usuarios WHERE id = ?", (usuario_id,)
        ).fetchone()
        if not linha:
            return None
        permissoes = _permissoes_do_usuario(conn, usuario_id)
        papeis = _papeis_do_usuario(conn, usuario_id)
    return _usuario_da_linha(linha, permissoes, papeis)


def listar_usuarios() -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute(
            "SELECT * FROM usuarios ORDER BY nome COLLATE NOCASE"
        ).fetchall()
        saida = [
            _usuario_da_linha(
                linha,
                _permissoes_do_usuario(conn, linha["id"]),
                _papeis_do_usuario(conn, linha["id"]),
            )
            for linha in linhas
        ]
    return saida


def autenticar(email: str, senha: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            "SELECT * FROM usuarios WHERE email = ? COLLATE NOCASE", (email,)
        ).fetchone()
        if not linha or not linha["ativo"]:
            return None
        if not conferir_senha(senha, linha["senha_hash"]):
            return None
        permissoes = _permissoes_do_usuario(conn, linha["id"])
        papeis = _papeis_do_usuario(conn, linha["id"])
    return _usuario_da_linha(linha, permissoes, papeis)


def criar_sessao(usuario_id: str, horas: int = SESSAO_HORAS) -> str:
    token = gerar_token()
    momento = agora()
    expira = (datetime.now(UTC) + timedelta(hours=horas)).isoformat(timespec="seconds")
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO sessoes
                (id, token_hash, usuario_id, criado_em, expira_em, ultimo_acesso, ativo)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (
                novo_id(),
                hash_token(token),
                usuario_id,
                momento,
                expira,
                momento,
            ),
        )
    return token


def validar_sessao(token: str) -> dict[str, Any] | None:
    with conectar() as conn:
        linha = conn.execute(
            """
            SELECT u.*, s.expira_em
              FROM sessoes s
              JOIN usuarios u ON u.id = s.usuario_id
             WHERE s.token_hash = ? AND s.ativo = 1 AND u.ativo = 1 AND s.expira_em > ?
            """,
            (hash_token(token), agora()),
        ).fetchone()
        if not linha:
            return None
        conn.execute(
            "UPDATE sessoes SET ultimo_acesso = ? WHERE token_hash = ?",
            (agora(), hash_token(token)),
        )
        permissoes = _permissoes_do_usuario(conn, linha["id"])
        papeis = _papeis_do_usuario(conn, linha["id"])
    usuario = _usuario_da_linha(linha, permissoes, papeis)
    usuario["autenticado"] = True
    usuario["auth"] = True
    return usuario


def apagar_sessao(token: str) -> None:
    with conectar() as conn:
        conn.execute(
            "UPDATE sessoes SET ativo = 0 WHERE token_hash = ?", (hash_token(token),)
        )


def criar_usuario(
    nome: str,
    email: str,
    senha: str,
    *,
    admin: bool = False,
    empresa_id: str | None = None,
    papeis: list[str] | None = None,
) -> dict[str, Any]:
    usuario_id = novo_id()
    momento = agora()
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO usuarios
                (id, nome, email, senha_hash, admin, ativo, empresa_id, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                usuario_id,
                nome,
                email,
                hash_senha(senha),
                int(admin),
                empresa_id,
                momento,
                momento,
            ),
        )
        for papel_id in papeis or []:
            conn.execute(
                "INSERT OR IGNORE INTO usuario_papeis (usuario_id, papel_id) VALUES (?, ?)",
                (usuario_id, papel_id),
            )
        if admin:
            conn.execute(
                "INSERT OR IGNORE INTO usuario_papeis (usuario_id, papel_id) VALUES (?, ?)",
                (usuario_id, PAPEL_ADMIN),
            )
    return obter_usuario(usuario_id)


def atualizar_usuario(
    usuario_id: str,
    *,
    ativo: bool | None = None,
    admin: bool | None = None,
    senha: str | None = None,
) -> dict[str, Any] | None:
    with conectar() as conn:
        atual = conn.execute(
            "SELECT * FROM usuarios WHERE id = ?", (usuario_id,)
        ).fetchone()
        if not atual:
            return None
        conn.execute(
            """
            UPDATE usuarios
               SET ativo = ?, admin = ?, senha_hash = ?, atualizado_em = ?
             WHERE id = ?
            """,
            (
                int(ativo if ativo is not None else atual["ativo"]),
                int(admin if admin is not None else atual["admin"]),
                hash_senha(senha) if senha else atual["senha_hash"],
                agora(),
                usuario_id,
            ),
        )
    return obter_usuario(usuario_id)


def atribuir_papel(usuario_id: str, papel_id: str) -> bool:
    with conectar() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO usuario_papeis (usuario_id, papel_id) VALUES (?, ?)",
            (usuario_id, papel_id),
        )
    return cursor.rowcount > 0


def remover_papel(usuario_id: str, papel_id: str) -> bool:
    with conectar() as conn:
        cursor = conn.execute(
            "DELETE FROM usuario_papeis WHERE usuario_id = ? AND papel_id = ?",
            (usuario_id, papel_id),
        )
    return cursor.rowcount > 0


def listar_permissoes() -> list[dict[str, str]]:
    with conectar() as conn:
        linhas = conn.execute(
            "SELECT chave, descricao FROM permissoes ORDER BY chave"
        ).fetchall()
    return [{"chave": linha["chave"], "descricao": linha["descricao"]} for linha in linhas]


def listar_papeis() -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute("SELECT * FROM papeis ORDER BY nome COLLATE NOCASE").fetchall()
        saida = []
        for linha in linhas:
            permissoes = conn.execute(
                "SELECT permissao FROM papel_permissoes WHERE papel_id = ? ORDER BY permissao",
                (linha["id"],),
            ).fetchall()
            saida.append(
                {
                    "id": linha["id"],
                    "nome": linha["nome"],
                    "descricao": linha["descricao"],
                    "permissoes": [item["permissao"] for item in permissoes],
                    "criado_em": linha["criado_em"],
                }
            )
    return saida


def criar_papel(
    nome: str,
    descricao: str = "",
    permissoes: list[str] | None = None,
) -> dict[str, Any]:
    papel_id = novo_id()
    with conectar() as conn:
        conn.execute(
            "INSERT INTO papeis (id, nome, descricao, criado_em) VALUES (?, ?, ?, ?)",
            (papel_id, nome, descricao, agora()),
        )
        for permissao in permissoes or []:
            conn.execute(
                "INSERT OR IGNORE INTO papel_permissoes (papel_id, permissao) VALUES (?, ?)",
                (papel_id, permissao),
            )
    return next(papel for papel in listar_papeis() if papel["id"] == papel_id)


def definir_permissoes_papel(papel_id: str, permissoes: list[str]) -> dict[str, Any] | None:
    atual = next((papel for papel in listar_papeis() if papel["id"] == papel_id), None)
    if not atual:
        return None
    with conectar() as conn:
        conn.execute("DELETE FROM papel_permissoes WHERE papel_id = ?", (papel_id,))
        for permissao in permissoes:
            conn.execute(
                "INSERT OR IGNORE INTO papel_permissoes (papel_id, permissao) VALUES (?, ?)",
                (papel_id, permissao),
            )
    return next(papel for papel in listar_papeis() if papel["id"] == papel_id)


def listar_empresas() -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute("SELECT * FROM empresas ORDER BY nome COLLATE NOCASE").fetchall()
    return [
        {
            "id": linha["id"],
            "nome": linha["nome"],
            "criado_em": linha["criado_em"],
        }
        for linha in linhas
    ]


def criar_empresa(nome: str) -> dict[str, Any]:
    empresa_id = novo_id()
    with conectar() as conn:
        conn.execute(
            "INSERT INTO empresas (id, nome, criado_em) VALUES (?, ?, ?)",
            (empresa_id, nome, agora()),
        )
    return next(empresa for empresa in listar_empresas() if empresa["id"] == empresa_id)


def registrar_auditoria(
    acao: str,
    ator: str,
    *,
    alvo: str = "",
    detalhe: str = "",
    ip: str = "",
) -> None:
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO auditoria (acao, ator, alvo, detalhe, ip, criado_em)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (acao, ator, alvo, detalhe, ip, agora()),
        )


def listar_auditoria(limite: int = 100) -> list[dict[str, Any]]:
    with conectar() as conn:
        linhas = conn.execute(
            "SELECT * FROM auditoria ORDER BY id DESC LIMIT ?", (limite,)
        ).fetchall()
    return [
        {
            "id": linha["id"],
            "acao": linha["acao"],
            "ator": linha["ator"],
            "alvo": linha["alvo"],
            "detalhe": linha["detalhe"],
            "ip": linha["ip"],
            "criado_em": linha["criado_em"],
        }
        for linha in linhas
    ]
