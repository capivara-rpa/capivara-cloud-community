"""Conector de banco de dados: PostgreSQL, MySQL/MariaDB, SQL Server e SQLite.

Os drivers são importados só na hora de conectar (extra ``[bancos]``). O SQLite usa a
biblioteca padrão e só abre arquivos dentro da pasta de dados do Cloud. Nomes de tabela
e coluna passam por validação e são citados por dialeto; valores vão sempre como
parâmetros da consulta.
"""

from __future__ import annotations

import base64
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from .config import BANCO, PASTA_DADOS
from .template import validar_host

DIALETOS = ("postgresql", "mysql", "sqlserver", "sqlite")
_APELIDOS = {
    "postgres": "postgresql",
    "pg": "postgresql",
    "mariadb": "mysql",
    "mssql": "sqlserver",
    "sql_server": "sqlserver",
    "sqlite3": "sqlite",
}
_PORTAS = {"postgresql": 5432, "mysql": 3306, "sqlserver": 1433}
_IDENTIFICADOR = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
LIMITE_MAXIMO = 1000

MODELO_CREDENCIAL = {
    "tipo": "postgresql",
    "host": "db.minhaloja.com.br",
    "porta": 5432,
    "banco": "loja",
    "usuario": "capivara_leitura",
    "senha": "segredo",
    "ssl": "prefer",
}


def dialeto_da_credencial(cred: dict[str, Any]) -> str:
    bruto = str(cred.get("tipo") or cred.get("dialeto") or "").strip().lower()
    dialeto = _APELIDOS.get(bruto, bruto)
    if dialeto not in DIALETOS:
        raise ValueError(
            "Credencial de banco precisa de 'tipo': postgresql, mysql, sqlserver ou sqlite."
        )
    return dialeto


def _arquivo_sqlite(caminho: str) -> Path:
    relativo = Path(str(caminho or "").strip())
    if not relativo.name:
        raise ValueError("Informe o 'arquivo' do SQLite (relativo à pasta de dados).")
    base = PASTA_DADOS.resolve()
    destino = (base / relativo).resolve()
    if base not in destino.parents:
        raise ValueError("O arquivo SQLite precisa ficar dentro da pasta de dados do Cloud.")
    if destino == BANCO.resolve():
        raise ValueError("Este arquivo é interno do Cloud e não pode ser aberto por um fluxo.")
    if not destino.exists():
        raise ValueError(f"Arquivo SQLite não encontrado: {relativo}")
    return destino


def arquivo_interno(caminho: Any) -> bool:
    """Banco do próprio Cloud ou de "Minhas bases" (que registra a conexão sozinha)."""
    if not caminho:
        return False
    destino = (PASTA_DADOS / str(caminho)).resolve()
    return destino == BANCO.resolve() or _e_base(destino)


def _e_base(arquivo: Path) -> bool:
    return (PASTA_DADOS / "bases").resolve() in arquivo.parents


def _autorizar_sqlite(acao: int, alvo: str | None, *_: Any) -> int:
    """Um fluxo só mexe no arquivo da própria conexão: ``ATTACH`` abriria o de outra empresa
    (ou o banco do Cloud)."""
    if acao in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


# Em "Minhas bases" um fluxo lê, inclui e altera. Apagar é de quem tem a permissão
# ``bases.apagar``, pela tela; criar ou mudar tabela também é só por lá.
_FORA_DO_FLUXO = {
    getattr(sqlite3, f"SQLITE_{nome}")
    for nome in (
        "DELETE", "DROP_TABLE", "DROP_TRIGGER", "DROP_INDEX", "DROP_VIEW", "ALTER_TABLE",
        "CREATE_TABLE", "CREATE_TRIGGER", "CREATE_INDEX", "CREATE_VIEW",
    )
}  # fmt: skip


def _autorizar_base(acao: int, alvo: str | None, *_: Any) -> int:
    escrita = acao in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE)
    if acao in _FORA_DO_FLUXO or (escrita and str(alvo or "").startswith("_capivara_")):
        return sqlite3.SQLITE_DENY
    return _autorizar_sqlite(acao, alvo)


def _driver_ausente(pacote: str) -> ValueError:
    return ValueError(
        f"Driver '{pacote}' não instalado. Rode: pip install 'capivara-cloud[bancos]'"
    )


@contextmanager
def conectar(cred: dict[str, Any]) -> Iterator[tuple[Any, str]]:
    """Abre a conexão e devolve ``(conexao, dialeto)``; fecha ao sair."""
    dialeto = dialeto_da_credencial(cred)
    if dialeto == "sqlite":
        arquivo = _arquivo_sqlite(cred.get("arquivo"))
        conexao: Any = sqlite3.connect(arquivo, timeout=10)
        conexao.set_authorizer(_autorizar_base if _e_base(arquivo) else _autorizar_sqlite)
    else:
        host = str(cred.get("host") or "").strip()
        validar_host(host)
        porta = int(cred.get("porta") or _PORTAS[dialeto])
        banco = str(cred.get("banco") or cred.get("database") or "")
        usuario = str(cred.get("usuario") or cred.get("user") or "")
        senha = str(cred.get("senha") or cred.get("password") or "")
        if dialeto == "postgresql":
            try:
                import psycopg
            except ImportError as exc:
                raise _driver_ausente("psycopg") from exc
            conexao = psycopg.connect(
                host=host,
                port=porta,
                dbname=banco,
                user=usuario,
                password=senha,
                connect_timeout=10,
                sslmode=str(cred.get("ssl") or "prefer"),
            )
        elif dialeto == "mysql":
            try:
                import pymysql
            except ImportError as exc:
                raise _driver_ausente("pymysql") from exc
            conexao = pymysql.connect(
                host=host,
                port=porta,
                user=usuario,
                password=senha,
                database=banco or None,
                connect_timeout=10,
                charset="utf8mb4",
            )
        else:
            try:
                import pymssql
            except ImportError as exc:
                raise _driver_ausente("pymssql") from exc
            conexao = pymssql.connect(
                server=host,
                port=str(porta),
                user=usuario,
                password=senha,
                database=banco,
                login_timeout=10,
            )
    try:
        yield conexao, dialeto
        conexao.commit()
    except BaseException:
        conexao.rollback()
        raise
    finally:
        conexao.close()


def citar(nome: str, dialeto: str) -> str:
    """Cita ``tabela`` ou ``esquema.tabela`` com segurança para o dialeto."""
    partes = [parte.strip() for parte in str(nome or "").split(".")]
    if not partes or len(partes) > 3 or not all(_IDENTIFICADOR.match(p) for p in partes):
        raise ValueError(f"Nome inválido: '{nome}'. Use letras, números e _ (ex.: vendas.pedidos).")
    if dialeto == "mysql":
        return ".".join(f"`{parte}`" for parte in partes)
    if dialeto == "sqlserver":
        return ".".join(f"[{parte}]" for parte in partes)
    return ".".join(f'"{parte}"' for parte in partes)


def adaptar_sql(sql: str, dialeto: str, com_parametros: bool) -> str:
    """Escrevemos com ``?``; PostgreSQL, MySQL e SQL Server usam ``%s``."""
    if dialeto == "sqlite" or not com_parametros:
        return sql
    return sql.replace("%", "%%").replace("?", "%s")


def selecionar(
    dialeto: str,
    colunas: str,
    origem: str,
    *,
    onde: str = "",
    ordem: str = "",
    limite: int | None = None,
) -> str:
    """Monta um SELECT com LIMIT (ou TOP no SQL Server)."""
    topo = f"TOP {int(limite)} " if limite and dialeto == "sqlserver" else ""
    sql = f"SELECT {topo}{colunas} FROM {origem}"
    if onde:
        sql += f" WHERE {onde}"
    if ordem:
        sql += f" ORDER BY {ordem}"
    if limite and dialeto != "sqlserver":
        sql += f" LIMIT {int(limite)}"
    return sql


def valor_json(valor: Any) -> Any:
    """Converte tipos de banco para algo que vira JSON e cabe num template."""
    if valor is None or isinstance(valor, (bool, int, float, str)):
        return valor
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else float(valor)
    if isinstance(valor, (datetime, date, time)):
        return valor.isoformat()
    if isinstance(valor, timedelta):
        return valor.total_seconds()
    if isinstance(valor, uuid.UUID):
        return str(valor)
    if isinstance(valor, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(valor)).decode()
    return str(valor)


def executar_sql(
    conexao: Any,
    dialeto: str,
    sql: str,
    parametros: list[Any] | tuple[Any, ...] | None = None,
    *,
    limite: int | None = None,
    brutos: bool = False,
) -> list[dict[str, Any]]:
    """Executa e devolve as linhas como dicionários (valores JSON, salvo ``brutos``)."""
    parametros = list(parametros or [])
    cursor = conexao.cursor()
    try:
        cursor.execute(adaptar_sql(sql, dialeto, bool(parametros)), parametros)
        if not cursor.description:
            return []
        nomes = [str(coluna[0]) for coluna in cursor.description]
        linhas = cursor.fetchmany(limite) if limite else cursor.fetchall()
    finally:
        cursor.close()
    if brutos:
        return [dict(zip(nomes, linha, strict=False)) for linha in linhas]
    return [
        {nome: valor_json(valor) for nome, valor in zip(nomes, linha, strict=False)}
        for linha in linhas
    ]


def listar_tabelas(cred: dict[str, Any]) -> list[str]:
    with conectar(cred) as (conexao, dialeto):
        if dialeto == "sqlite":
            linhas = executar_sql(
                conexao,
                dialeto,
                "SELECT name AS nome FROM sqlite_master "
                "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
                "AND name NOT LIKE '\\_capivara\\_%' ESCAPE '\\' ORDER BY name",
            )
        elif dialeto == "mysql":
            linhas = executar_sql(
                conexao,
                dialeto,
                "SELECT table_name AS nome FROM information_schema.tables "
                "WHERE table_schema = DATABASE() ORDER BY table_name",
            )
        else:
            linhas = executar_sql(
                conexao,
                dialeto,
                "SELECT CASE WHEN table_schema IN ('public', 'dbo') THEN table_name "
                "ELSE table_schema + '.' + table_name END AS nome "
                "FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog', 'information_schema', 'sys') "
                "ORDER BY 1"
                if dialeto == "sqlserver"
                else "SELECT CASE WHEN table_schema = 'public' THEN table_name "
                "ELSE table_schema || '.' || table_name END AS nome "
                "FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
                "ORDER BY 1",
            )
    return [str(linha["nome"]) for linha in linhas]


def listar_colunas(cred: dict[str, Any], tabela: str) -> list[dict[str, str]]:
    with conectar(cred) as (conexao, dialeto):
        origem = citar(tabela, dialeto)
        if dialeto == "sqlite":
            linhas = executar_sql(conexao, dialeto, f"PRAGMA table_info({origem})")
            return [{"nome": str(item["name"]), "tipo": str(item["type"])} for item in linhas]
        partes = tabela.split(".")
        nome = partes[-1]
        esquema = partes[-2] if len(partes) > 1 else None
        filtro = "table_name = ?"
        parametros: list[Any] = [nome]
        if esquema:
            filtro += " AND table_schema = ?"
            parametros.append(esquema)
        elif dialeto == "mysql":
            filtro += " AND table_schema = DATABASE()"
        elif dialeto == "postgresql":
            filtro += " AND table_schema = 'public'"
        linhas = executar_sql(
            conexao,
            dialeto,
            "SELECT column_name AS nome, data_type AS tipo "
            f"FROM information_schema.columns WHERE {filtro} ORDER BY ordinal_position",
            parametros,
        )
    return [{"nome": str(item["nome"]), "tipo": str(item["tipo"])} for item in linhas]


def _limite(config: dict[str, Any], padrao: int = 100) -> int:
    try:
        return max(1, min(int(config.get("limite") or padrao), LIMITE_MAXIMO))
    except (TypeError, ValueError):
        return padrao


def _parametros(config: dict[str, Any]) -> list[Any]:
    from .template import json_ou_texto

    bruto = json_ou_texto(config.get("parametros"), [])
    if bruto in (None, ""):
        return []
    if isinstance(bruto, list):
        return bruto
    return [bruto]


def consulta_somente_leitura(sql: str) -> str:
    """Aceita um único SELECT/WITH (sem ``;`` no meio)."""
    texto = str(sql or "").strip().rstrip(";").strip()
    if not texto:
        raise ValueError("Informe a consulta SQL.")
    if ";" in texto:
        raise ValueError("Use uma única consulta (sem ';').")
    if not re.match(r"^(select|with)\b", texto, re.IGNORECASE):
        raise ValueError("A consulta precisa começar com SELECT ou WITH.")
    return texto


def executar_banco(config: dict[str, Any], cred: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "consultar").lower()
    if acao == "listar_tabelas":
        tabelas = listar_tabelas(cred)
        return {"tabelas": tabelas, "total": len(tabelas)}
    if acao == "listar_colunas":
        colunas = listar_colunas(cred, str(config.get("tabela") or ""))
        return {"colunas": colunas, "total": len(colunas)}
    if acao == "buscar_registro":
        return _buscar_registro(config, cred)
    if acao == "consultar":
        sql = consulta_somente_leitura(str(config.get("sql") or ""))
        with conectar(cred) as (conexao, dialeto):
            linhas = executar_sql(
                conexao, dialeto, sql, _parametros(config), limite=_limite(config)
            )
        return {"linhas": linhas, "total": len(linhas), "primeira": linhas[0] if linhas else {}}
    if acao == "executar":
        sql = str(config.get("sql") or "").strip().rstrip(";")
        if not sql or ";" in sql:
            raise ValueError("Informe um único comando SQL (sem ';').")
        with conectar(cred) as (conexao, dialeto):
            cursor = conexao.cursor()
            try:
                parametros = _parametros(config)
                cursor.execute(adaptar_sql(sql, dialeto, bool(parametros)), parametros)
                afetadas = cursor.rowcount
            except sqlite3.DatabaseError as exc:
                if "authoriz" in str(exc):
                    raise ValueError(
                        "Este comando não é permitido aqui. Em Minhas bases, um fluxo pode ler, "
                        "incluir e alterar; apagar só pela tela, com permissão."
                    ) from exc
                raise
            finally:
                cursor.close()
        return {"linhas_afetadas": afetadas}
    raise ValueError(f"Ação de banco desconhecida: {acao}")


def _buscar_registro(config: dict[str, Any], cred: dict[str, Any]) -> dict[str, Any]:
    tabela = str(config.get("tabela") or "")
    coluna = str(config.get("coluna") or "id")
    valor = config.get("valor")
    if valor in (None, ""):
        raise ValueError("Informe o valor a buscar.")
    with conectar(cred) as (conexao, dialeto):
        sql = selecionar(
            dialeto,
            "*",
            citar(tabela, dialeto),
            onde=f"{citar(coluna, dialeto)} = ?",
            limite=1,
        )
        linhas = executar_sql(conexao, dialeto, sql, [valor], limite=1)
    registro = {
        chave: ("" if item is None else item)
        for chave, item in (linhas[0] if linhas else {}).items()
    }
    saida: dict[str, Any] = {"encontrado": bool(linhas), "registro": registro}
    exigir = str(config.get("parar_se_vazio") or "").strip()
    if not linhas:
        saida.update(fim=True, motivo=f"Nenhum registro em {tabela} com {coluna} = {valor}.")
    elif exigir and registro.get(exigir) in (None, ""):
        saida.update(fim=True, motivo=f"Registro sem '{exigir}'; fluxo encerrado sem envio.")
    else:
        coluna_regra = str(config.get("continuar_se_coluna") or "").strip()
        if coluna_regra:
            esperado = str(config.get("continuar_se_valor") or "").strip()
            atual = str(registro.get(coluna_regra, "")).strip()
            if atual.lower() != esperado.lower():
                saida.update(
                    fim=True,
                    motivo=f"{coluna_regra} = '{atual}' (esperado '{esperado}'); "
                    "fluxo encerrado sem erro.",
                )
    return saida


def _campo(nome: str, rotulo: str, tipo: str = "text", **extra: Any) -> dict[str, Any]:
    campo = {
        "nome": nome,
        "rotulo": rotulo,
        "tipo": tipo,
        "placeholder": extra.pop("placeholder", ""),
        "ajuda": extra.pop("ajuda", ""),
        "opcoes": extra.pop("opcoes", []),
        "padrao": extra.pop("padrao", ""),
        "obrigatorio": extra.pop("obrigatorio", False),
    }
    campo.update(extra)
    return campo


ACOES = ["consultar", "buscar_registro", "executar", "listar_tabelas", "listar_colunas"]

CONECTOR: dict[str, Any] = {
    "tipo": "banco_dados",
    "nome": "Banco de dados",
    "categoria": "Ações",
    "conjunto": "Dados",
    "icone": "⛁",
    "cor": "#336791",
    "descricao": "Consulta e grava em PostgreSQL, MySQL, SQL Server ou SQLite.",
    "docs": "",
    "entradas": 1,
    "saidas": 1,
    "credencial_tipo": "banco",
    "modelo_credencial": MODELO_CREDENCIAL,
    "logo": "/static/img/logos/banco.svg",
    "campos": [
        _campo("acao", "Ação", "select", opcoes=ACOES, padrao="consultar"),
        _campo("credencial", "Conexão do banco", "credencial", obrigatorio=True),
        _campo(
            "tabela",
            "Tabela",
            "tabela",
            placeholder="clientes",
            obrigatorio=True,
            mostrar_se={"acao": ["buscar_registro", "listar_colunas"]},
        ),
        _campo(
            "coluna",
            "Coluna de busca",
            "coluna",
            placeholder="id",
            padrao="id",
            mostrar_se={"acao": ["buscar_registro"]},
        ),
        _campo(
            "valor",
            "Valor",
            placeholder="{{ entrada.cliente_id }}",
            obrigatorio=True,
            mostrar_se={"acao": ["buscar_registro"]},
        ),
        _campo(
            "parar_se_vazio",
            "Encerrar se faltar a coluna",
            "coluna",
            placeholder="email",
            ajuda="Opcional: se o registro não tiver este campo, o fluxo para sem erro.",
            mostrar_se={"acao": ["buscar_registro"]},
        ),
        _campo(
            "continuar_se_coluna",
            "Só continuar se a coluna",
            "coluna",
            placeholder="status",
            ajuda="Opcional: com o valor abaixo, o fluxo para sem erro se o registro mudou "
            "(ex.: a cobrança já foi paga).",
            mostrar_se={"acao": ["buscar_registro"]},
        ),
        _campo(
            "continuar_se_valor",
            "for igual a",
            placeholder="aberto",
            mostrar_se={"acao": ["buscar_registro"]},
        ),
        _campo(
            "sql",
            "SQL",
            "textarea",
            placeholder="SELECT * FROM pedidos WHERE status = ?",
            ajuda="Use ? para os parâmetros. Consultar aceita só SELECT/WITH.",
            obrigatorio=True,
            mostrar_se={"acao": ["consultar", "executar"]},
        ),
        _campo(
            "parametros",
            "Parâmetros (JSON)",
            "textarea",
            placeholder='["{{ entrada.status }}"]',
            mostrar_se={"acao": ["consultar", "executar"]},
        ),
        _campo(
            "limite",
            "Limite de linhas",
            "number",
            padrao=100,
            mostrar_se={"acao": ["consultar"]},
        ),
    ],
}
