"""Gatilhos que vigiam dados (estilo Zapier): banco de dados, planilhas e caixa de e-mail.

O agendador chama :func:`verificar_gatilhos` a cada volta. Para cada fluxo **ativo** cujo
primeiro nó é um gatilho de dados, a verificação acontece no intervalo configurado e cada
registro novo (ou alterado) dispara uma execução do fluxo com o registro em ``entrada``.

O progresso fica no SQLite do Cloud (tabelas ``gatilhos`` e ``gatilhos_vistos``):

- ``cursor`` guarda até onde já lemos (maior id, maior data, número da linha...);
- ``gatilhos_vistos`` guarda, por chave, o último valor visto (status do pedido, data da
  última compra, hash da linha) para não repetir disparos.

E-mail (``gatilho_email``): o cursor é o maior UID já lido da pasta IMAP (com o
``UIDVALIDITY``, que muda se o servidor renumerar a pasta). Cada e-mail novo com anexo da
extensão pedida dispara o fluxo com remetente, assunto, texto e os anexos em base64.

Na primeira verificação o gatilho só marca o ponto de partida (não dispara para o que já
existia), a menos que ``processar_existentes`` esteja ligado. Mudou a configuração do
gatilho, o progresso recomeça.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from . import bancos, db
from .config import FUSO

logger = logging.getLogger("capivara_cloud.gatilhos")

TIPOS_SENTINELA = {"gatilho_banco", "gatilho_planilha", "gatilho_email"}
ROTULOS_GATILHO = {
    "gatilho_banco": "banco",
    "gatilho_planilha": "planilha",
    "gatilho_email": "email",
}
MODOS_BANCO = ["novo_registro", "registro_alterado", "sem_atividade", "prazo", "agenda", "consulta"]
MODOS_PLANILHA = ["nova_linha", "linha_alterada"]
LIMITE_PADRAO = 50
AMOSTRAS = 20
LIMITE_FOTO = 200_000
MARGEM_SEM_ATIVIDADE = timedelta(days=7)
# Configuração que não muda "o que" é vigiado: alterar não reinicia o progresso.
_CAMPOS_DE_AGENDA = {"intervalo_minutos", "janela_envio", "limite"}

_trava = threading.Lock()
_SEM_CURSOR = object()


@dataclass
class Evento:
    entrada: dict[str, Any] | None
    cursor: Any = _SEM_CURSOR
    visto: tuple[str, str] | None = None


# --------------------------------------------------------------------------- utilidades


def _fuso() -> ZoneInfo:
    try:
        return ZoneInfo(FUSO)
    except Exception:  # noqa: BLE001 - fuso inválido cai para São Paulo
        return ZoneInfo("America/Sao_Paulo")


def agora_local() -> datetime:
    """Agora no fuso do Cloud (``CAPIVARA_CLOUD_FUSO``), sem fuso: é assim que os bancos dos
    clientes costumam guardar datas, e é assim que o gatilho compara (não no fuso da máquina)."""
    return datetime.now(UTC).astimezone(_fuso()).replace(tzinfo=None)


def _inteiro(valor: Any, padrao: int, minimo: int, maximo: int) -> int:
    try:
        return max(minimo, min(int(float(valor)), maximo))
    except (TypeError, ValueError):
        return padrao


def _ligado(valor: Any) -> bool:
    if isinstance(valor, bool):
        return valor
    return str(valor or "").strip().lower() in {"1", "true", "sim", "yes", "s"}


def intervalo_minutos(config: dict[str, Any]) -> int:
    return _inteiro(config.get("intervalo_minutos"), 5, 1, 1440)


def _limite(config: dict[str, Any]) -> int:
    return _inteiro(config.get("limite"), LIMITE_PADRAO, 1, 500)


def dentro_da_janela(config: dict[str, Any], quando: datetime | None = None) -> bool:
    """``janela_envio`` no formato ``09:00-20:00`` (vazio = qualquer hora)."""
    janela = str(config.get("janela_envio") or "").strip()
    if not janela:
        return True
    try:
        inicio_txt, fim_txt = (parte.strip() for parte in janela.split("-", 1))
        inicio = time.fromisoformat(inicio_txt)
        fim = time.fromisoformat(fim_txt)
    except ValueError as exc:
        raise ValueError("Janela de envio inválida. Use HH:MM-HH:MM, ex.: 09:00-20:00.") from exc
    agora = (quando or datetime.now(UTC)).astimezone(_fuso()).time()
    if inicio <= fim:
        return inicio <= agora < fim
    return agora >= inicio or agora < fim


def assinatura(tipo: str, config: dict[str, Any]) -> str:
    relevante = {k: v for k, v in sorted(config.items()) if k not in _CAMPOS_DE_AGENDA}
    texto = json.dumps([tipo, relevante], ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(texto.encode()).hexdigest()[:24]


def _codificar(valor: Any) -> Any:
    """Cursor com tipo preservado (datas voltam como datas para o driver)."""
    if isinstance(valor, datetime):
        return {"$": "datetime", "v": valor.isoformat()}
    if isinstance(valor, date):
        return {"$": "date", "v": valor.isoformat()}
    if isinstance(valor, Decimal):
        return {"$": "decimal", "v": str(valor)}
    return bancos.valor_json(valor)


def _decodificar(valor: Any) -> Any:
    if isinstance(valor, dict) and "$" in valor:
        tipo, bruto = valor["$"], valor.get("v")
        if tipo == "datetime":
            return datetime.fromisoformat(bruto)
        if tipo == "date":
            return date.fromisoformat(bruto)
        if tipo == "decimal":
            return Decimal(bruto)
    return valor


def _pegar(linha: dict[str, Any], coluna: str) -> Any:
    """Lê a coluna sem depender de maiúsculas/minúsculas (cada banco devolve de um jeito)."""
    if coluna in linha:
        return linha[coluna]
    alvo = coluna.split(".")[-1].lower()
    for chave, valor in linha.items():
        if str(chave).lower() == alvo:
            return valor
    raise ValueError(f"A coluna '{coluna}' não veio na consulta.")


def _para_entrada(linha: dict[str, Any]) -> dict[str, Any]:
    """Valores prontos para template: JSON e ``NULL`` vira texto vazio."""
    return {
        str(chave): ("" if valor is None else bancos.valor_json(valor))
        for chave, valor in linha.items()
    }


def _texto(valor: Any) -> str:
    valor = bancos.valor_json(valor)
    return "" if valor is None else str(valor)


def _hash(linha: dict[str, Any]) -> str:
    texto = json.dumps(linha, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(texto.encode()).hexdigest()


def _ignorar(config: dict[str, Any], entrada: dict[str, Any]) -> bool:
    coluna = str(config.get("ignorar_sem") or "").strip()
    if not coluna:
        return False
    try:
        return _pegar(entrada, coluna) in (None, "")
    except ValueError:
        return True


def _credencial(nome: Any) -> dict[str, Any]:
    if not nome:
        raise ValueError("Escolha a conexão do banco de dados no gatilho.")
    registro = db.obter_credencial(str(nome), mascarar_dados=False)
    if not registro:
        raise ValueError(f"Credencial '{nome}' não encontrada.")
    return registro.get("dados", {})


def _data_param(momento: datetime, dialeto: str) -> Any:
    local = momento.astimezone(_fuso()).replace(tzinfo=None, microsecond=0)
    return local.strftime("%Y-%m-%d %H:%M:%S") if dialeto == "sqlite" else local


# --------------------------------------------------------------------------- banco


def _coletar_banco(
    workflow_id: str, config: dict[str, Any], estado: dict[str, Any], *, amostra: bool = False
) -> list[Evento]:
    modo = str(config.get("modo") or "novo_registro")
    if modo not in MODOS_BANCO:
        raise ValueError(f"Modo de gatilho desconhecido: {modo}")
    cred = _credencial(config.get("credencial"))
    limite = AMOSTRAS if amostra else _limite(config)
    with bancos.conectar(cred) as (conexao, dialeto):
        if modo == "novo_registro":
            return _banco_novo_registro(
                workflow_id, config, estado, conexao, dialeto, limite, amostra
            )
        if modo == "registro_alterado":
            return _banco_alterado(workflow_id, config, estado, conexao, dialeto, limite, amostra)
        if modo == "sem_atividade":
            return _banco_sem_atividade(
                workflow_id, config, estado, conexao, dialeto, limite, amostra
            )
        if modo == "prazo":
            return _banco_prazo(workflow_id, config, estado, conexao, dialeto, limite, amostra)
        if modo == "agenda":
            return _banco_agenda(workflow_id, config, estado, conexao, dialeto, limite, amostra)
        return _banco_consulta(workflow_id, config, estado, conexao, dialeto, limite, amostra)


def _filtro(config: dict[str, Any], dialeto: str) -> tuple[str, list[Any]]:
    """Filtro opcional ``coluna = valor`` (ex.: status = 'aberto')."""
    coluna = str(config.get("filtro_coluna") or "").strip()
    if not coluna:
        return "", []
    return f"{bancos.citar(coluna, dialeto)} = ?", [config.get("filtro_valor", "")]


def _e_tambem(*condicoes: str) -> str:
    return " AND ".join(f"({c})" for c in condicoes if c)


def _data_br(valor: Any) -> str:
    """``2026-12-07`` → ``07/12/2026``; com horário, ``07/12/2026 14:30``."""
    if isinstance(valor, datetime):
        momento = valor
    elif isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    else:
        try:
            momento = datetime.fromisoformat(str(valor).strip().replace("Z", ""))
        except ValueError:
            return str(valor or "")
    if momento.hour or momento.minute:
        return momento.strftime("%d/%m/%Y %H:%M")
    return momento.strftime("%d/%m/%Y")


def _tabela(config: dict[str, Any]) -> str:
    tabela = str(config.get("tabela") or "").strip()
    if not tabela:
        raise ValueError("Escolha a tabela que o gatilho vai vigiar.")
    return tabela


def _banco_novo_registro(workflow_id, config, estado, conexao, dialeto, limite, amostra):
    origem = bancos.citar(_tabela(config), dialeto)
    coluna = str(config.get("coluna_controle") or "id").strip()
    col = bancos.citar(coluna, dialeto)
    filtro, filtro_params = _filtro(config, dialeto)
    if amostra:
        linhas = bancos.executar_sql(
            conexao,
            dialeto,
            bancos.selecionar(
                dialeto, "*", origem, onde=filtro, ordem=f"{col} DESC", limite=limite
            ),
            filtro_params,
            limite=limite,
        )
        return [Evento(_para_entrada(linha)) for linha in linhas]
    if not estado.get("iniciado"):
        if not _ligado(config.get("processar_existentes")):
            # O ponto de partida ignora o filtro: é o maior valor da tabela inteira.
            maximo = bancos.executar_sql(
                conexao, dialeto, f"SELECT MAX({col}) AS maximo FROM {origem}", brutos=True
            )
            db.salvar_cursor_gatilho(
                workflow_id, _codificar(maximo[0]["maximo"] if maximo else None)
            )
            return []
        db.salvar_cursor_gatilho(workflow_id, None)
        estado["cursor"] = None
    cursor = _decodificar(estado.get("cursor"))
    if cursor is None:
        onde, parametros = f"{col} IS NOT NULL", []
    else:
        onde, parametros = f"{col} > ?", [cursor]
    # O filtro entra na consulta, mas o cursor avança pelo que foi lido: um registro que
    # entrar no filtro depois (ex.: mudou de status) não dispara aqui — use "prazo" ou
    # "registro alterado" para isso.
    onde, parametros = _e_tambem(onde, filtro), parametros + filtro_params
    sql = bancos.selecionar(dialeto, "*", origem, onde=onde, ordem=col, limite=limite)
    linhas = bancos.executar_sql(conexao, dialeto, sql, parametros, limite=limite, brutos=True)
    eventos = []
    for linha in linhas:
        entrada = _para_entrada(linha)
        eventos.append(
            Evento(
                None if _ignorar(config, entrada) else entrada,
                cursor=_codificar(_pegar(linha, coluna)),
            )
        )
    return eventos


def _banco_alterado(workflow_id, config, estado, conexao, dialeto, limite, amostra):
    origem = bancos.citar(_tabela(config), dialeto)
    coluna_data = str(config.get("coluna_data") or "atualizado_em").strip()
    chave = str(config.get("chave") or "id").strip()
    observada = str(config.get("coluna_observada") or "").strip()
    d, k = bancos.citar(coluna_data, dialeto), bancos.citar(chave, dialeto)
    filtro_coluna = str(config.get("filtro_coluna") or "").strip()
    filtro_valor = _texto(config.get("filtro_valor", ""))
    if amostra:
        filtro, filtro_params = _filtro(config, dialeto)
        sql = bancos.selecionar(dialeto, "*", origem, onde=filtro, ordem=f"{d} DESC", limite=limite)
        return [
            Evento(_para_entrada(linha))
            for linha in bancos.executar_sql(conexao, dialeto, sql, filtro_params, limite=limite)
        ]
    if not estado.get("iniciado"):
        if not _ligado(config.get("processar_existentes")):
            sql = bancos.selecionar(
                dialeto,
                f"{d} AS d, {k} AS k",
                origem,
                onde=f"{d} IS NOT NULL",
                ordem=f"{d} DESC, {k} DESC",
                limite=1,
            )
            ultimo = bancos.executar_sql(conexao, dialeto, sql, limite=1, brutos=True)
            cursor = [_codificar(ultimo[0]["d"]), _codificar(ultimo[0]["k"])] if ultimo else None
            if observada:
                # Foto do valor atual de cada registro: a 1ª mudança já chega com o anterior.
                o = bancos.citar(observada, dialeto)
                foto = bancos.executar_sql(
                    conexao,
                    dialeto,
                    f"SELECT {k} AS k, {o} AS o FROM {origem}",
                    limite=LIMITE_FOTO,
                )
                db.marcar_vistos_gatilho(
                    workflow_id, [(str(item["k"]), _texto(item["o"])) for item in foto]
                )
            db.salvar_cursor_gatilho(workflow_id, cursor)
            return []
        db.salvar_cursor_gatilho(workflow_id, None)
        estado["cursor"] = None
    cursor = estado.get("cursor")
    if cursor:
        data_cursor, chave_cursor = _decodificar(cursor[0]), _decodificar(cursor[1])
        onde = f"({d} > ?) OR ({d} = ? AND {k} > ?)"
        parametros = [data_cursor, data_cursor, chave_cursor]
    else:
        onde, parametros = f"{d} IS NOT NULL", []
    sql = bancos.selecionar(dialeto, "*", origem, onde=onde, ordem=f"{d}, {k}", limite=limite)
    linhas = bancos.executar_sql(conexao, dialeto, sql, parametros, limite=limite, brutos=True)
    chaves = [str(bancos.valor_json(_pegar(linha, chave))) for linha in linhas]
    vistos = db.vistos_do_gatilho(workflow_id, chaves) if observada else {}
    eventos = []
    for linha, id_linha in zip(linhas, chaves, strict=True):
        entrada = _para_entrada(linha)
        proximo_cursor = [_codificar(_pegar(linha, coluna_data)), _codificar(_pegar(linha, chave))]
        visto = None
        if observada:
            valor = _texto(_pegar(linha, observada))
            anterior = vistos.get(id_linha)
            visto = (id_linha, valor)
            vistos[id_linha] = valor
            # Registro novo não é "mudança": guarda o valor e espera a próxima alteração.
            if anterior is None or anterior == valor:
                eventos.append(Evento(None, cursor=proximo_cursor, visto=visto))
                continue
            entrada["_anterior"] = anterior
        # Filtro no Python (não na consulta): todas as mudanças atualizam o "visto", mas só
        # dispara quando o valor atual é o do filtro (ex.: status virou "enviado").
        if filtro_coluna and _texto(_pegar(linha, filtro_coluna)) != filtro_valor:
            entrada = None
        if entrada is not None and _ignorar(config, entrada):
            entrada = None
        eventos.append(Evento(entrada, cursor=proximo_cursor, visto=visto))
    return eventos


def _banco_sem_atividade(workflow_id, config, estado, conexao, dialeto, limite, amostra):
    origem = bancos.citar(_tabela(config), dialeto)
    referencia = bancos.citar(str(config.get("coluna_referencia") or "cliente_id"), dialeto)
    data = bancos.citar(str(config.get("coluna_data") or "criado_em"), dialeto)
    dias = _inteiro(config.get("dias_sem_atividade"), 90, 1, 3650)
    agora = datetime.now(UTC)
    corte = agora - timedelta(days=dias)
    sub = (
        f"SELECT {referencia} AS capivara_ref, MAX({data}) AS capivara_ultima "
        f"FROM {origem} WHERE {referencia} IS NOT NULL GROUP BY {referencia}"
    )
    onde = "u.capivara_ultima < ?"
    parametros: list[Any] = [_data_param(corte, dialeto)]
    if not amostra and not _ligado(config.get("processar_existentes")):
        # Só quem "virou" inativo há pouco: evita disparar para a base inteira na ativação.
        onde += " AND u.capivara_ultima >= ?"
        parametros.append(_data_param(corte - MARGEM_SEM_ATIVIDADE, dialeto))
    detalhes = str(config.get("tabela_detalhes") or "").strip()
    if detalhes:
        tabela_detalhes = bancos.citar(detalhes, dialeto)
        coluna_detalhes = bancos.citar(str(config.get("coluna_detalhes") or "id"), dialeto)
        colunas = "d.*, u.capivara_ref AS capivara_ref, u.capivara_ultima AS ultima_atividade"
        fonte = f"{tabela_detalhes} d JOIN ({sub}) u ON u.capivara_ref = d.{coluna_detalhes}"
    else:
        colunas = "u.capivara_ref AS capivara_ref, u.capivara_ultima AS ultima_atividade"
        fonte = f"({sub}) u"
    busca = AMOSTRAS if amostra else bancos.LIMITE_MAXIMO
    sql = bancos.selecionar(
        dialeto, colunas, fonte, onde=onde, ordem="u.capivara_ultima", limite=busca
    )
    linhas = bancos.executar_sql(conexao, dialeto, sql, parametros, limite=busca)
    if not estado.get("iniciado") and not amostra:
        db.salvar_cursor_gatilho(workflow_id, {"desde": agora.isoformat(timespec="seconds")})
    eventos: list[Evento] = []
    chaves = [str(_pegar(linha, "capivara_ref")) for linha in linhas]
    vistos = {} if amostra else db.vistos_do_gatilho(workflow_id, chaves)
    for linha, id_ref in zip(linhas, chaves, strict=True):
        entrada = _para_entrada(linha)
        entrada.pop("capivara_ref", None)
        entrada.setdefault("referencia", id_ref)
        entrada["dias_sem_atividade"] = dias
        valor = str(entrada.get("ultima_atividade"))
        if vistos.get(id_ref) == valor:
            continue
        if _ignorar(config, entrada):
            eventos.append(Evento(None, visto=(id_ref, valor)))
            continue
        eventos.append(Evento(entrada, visto=(id_ref, valor)))
        if len([e for e in eventos if e.entrada is not None]) >= limite:
            break
    return eventos


_UNIDADES = {"horas": 3600, "dias": 86400, "minutos": 60}


def _banco_prazo(workflow_id, config, estado, conexao, dialeto, limite, amostra):
    """Registros cuja data está chegando (antes) ou já passou (depois) de um prazo.

    Ex.: fatura que vence em 3 dias, pedido aguardando pagamento há 2 horas, entrega feita
    há 3 dias. Dispara uma vez por registro e data (mudou a data, pode disparar de novo).
    """
    origem = bancos.citar(_tabela(config), dialeto)
    coluna_data = str(config.get("coluna_data") or "data").strip()
    chave = str(config.get("chave") or "id").strip()
    d = bancos.citar(coluna_data, dialeto)
    quando = str(config.get("prazo_quando") or "antes").lower()
    if quando not in ("antes", "depois"):
        raise ValueError("Prazo: use 'antes' (a data está chegando) ou 'depois' (já passou).")
    unidade = str(config.get("prazo_unidade") or "dias").lower()
    if unidade not in _UNIDADES:
        raise ValueError("Prazo: a unidade deve ser minutos, horas ou dias.")
    quantidade = _inteiro(config.get("prazo_quantidade"), 1, 0, 3650)
    delta = timedelta(seconds=quantidade * _UNIDADES[unidade])
    agora = datetime.now(UTC)
    if quando == "antes":
        # Da meia-noite de hoje (datas sem horário que vencem hoje contam) até agora + prazo.
        hoje = agora.astimezone(_fuso()).replace(hour=0, minute=0, second=0, microsecond=0)
        onde = f"{d} >= ? AND {d} <= ?"
        inicio = hoje.strftime("%Y-%m-%d") if dialeto == "sqlite" else _data_param(hoje, dialeto)
        parametros: list[Any] = [inicio, _data_param(agora + delta, dialeto)]
        ordem = d
    else:
        onde = f"{d} <= ?"
        parametros = [_data_param(agora - delta, dialeto)]
        if not amostra and not _ligado(config.get("processar_existentes")):
            # Só o que venceu o prazo há pouco: evita disparar para o histórico inteiro.
            onde += f" AND {d} >= ?"
            parametros.append(_data_param(agora - delta - MARGEM_SEM_ATIVIDADE, dialeto))
        ordem = f"{d} DESC" if amostra else d
    filtro, filtro_params = _filtro(config, dialeto)
    onde, parametros = _e_tambem(onde, filtro), parametros + filtro_params
    busca = AMOSTRAS if amostra else bancos.LIMITE_MAXIMO
    sql = bancos.selecionar(dialeto, "*", origem, onde=onde, ordem=ordem, limite=busca)
    linhas = bancos.executar_sql(conexao, dialeto, sql, parametros, limite=busca, brutos=True)
    if not estado.get("iniciado") and not amostra:
        db.salvar_cursor_gatilho(workflow_id, {"desde": agora.isoformat(timespec="seconds")})
    chaves = [str(bancos.valor_json(_pegar(linha, chave))) for linha in linhas]
    vistos = {} if amostra else db.vistos_do_gatilho(workflow_id, chaves)
    eventos: list[Evento] = []
    for linha, id_linha in zip(linhas, chaves, strict=True):
        bruto = _pegar(linha, coluna_data)
        valor = _texto(bruto)
        if vistos.get(id_linha) == valor:
            continue
        entrada = _para_entrada(linha)
        entrada["data_prazo"] = _data_br(bruto)
        if _ignorar(config, entrada):
            eventos.append(Evento(None, visto=(id_linha, valor)))
            continue
        eventos.append(Evento(entrada, visto=(id_linha, valor)))
        if len([e for e in eventos if e.entrada is not None]) >= limite:
            break
    return eventos


def _banco_agenda(workflow_id, config, estado, conexao, dialeto, limite, amostra):
    """Disparo agendado para uma lista (ex.: informativo todo dia 5 às 9h).

    No horário do cron, percorre a tabela em lotes pela chave (``chave > última``) e dispara
    uma vez para cada registro; o lote seguinte sai nas próximas verificações, até acabar a
    lista. Depois espera o próximo horário.
    """
    from .agendador import proxima_execucao, validar_expressao

    expressao = validar_expressao("cron", str(config.get("expressao_cron") or ""))
    origem = bancos.citar(_tabela(config), dialeto)
    chave = str(config.get("chave") or "id").strip()
    k = bancos.citar(chave, dialeto)
    filtro, filtro_params = _filtro(config, dialeto)
    if amostra:
        sql = bancos.selecionar(dialeto, "*", origem, onde=filtro, ordem=k, limite=limite)
        linhas = bancos.executar_sql(conexao, dialeto, sql, filtro_params, limite=limite)
        return [Evento(_para_entrada(linha)) for linha in linhas]
    agora = datetime.now(UTC)
    if not estado.get("iniciado"):
        proxima = proxima_execucao("cron", expressao, agora=agora)
        db.salvar_cursor_gatilho(workflow_id, {"proxima": proxima, "pendente": False})
        return []
    cursor = dict(estado.get("cursor") or {})
    if not cursor.get("proxima"):
        cursor["proxima"] = proxima_execucao("cron", expressao, agora=agora)
    if agora >= datetime.fromisoformat(cursor["proxima"]):
        cursor = {
            "periodo": cursor["proxima"],
            "proxima": proxima_execucao("cron", expressao, agora=agora),
            "pendente": True,
            "ultima_chave": None,
        }
    elif not cursor.get("pendente"):
        return []
    ultima = _decodificar(cursor.get("ultima_chave"))
    onde, parametros = (f"{k} > ?", [ultima]) if ultima is not None else ("", [])
    onde, parametros = _e_tambem(onde, filtro), parametros + filtro_params
    sql = bancos.selecionar(dialeto, "*", origem, onde=onde, ordem=k, limite=limite)
    linhas = bancos.executar_sql(conexao, dialeto, sql, parametros, limite=limite, brutos=True)
    if not linhas:
        db.salvar_cursor_gatilho(workflow_id, {**cursor, "pendente": False})
        return []
    eventos = []
    for indice, linha in enumerate(linhas):
        ultimo = indice == len(linhas) - 1
        proximo_cursor = {
            **cursor,
            "ultima_chave": _codificar(_pegar(linha, chave)),
            # Lote cheio: pode haver mais; o próximo lote sai na próxima verificação.
            "pendente": not (ultimo and len(linhas) < limite),
        }
        entrada = _para_entrada(linha)
        if cursor.get("periodo"):
            entrada["periodo"] = _data_br(
                datetime.fromisoformat(cursor["periodo"]).astimezone(_fuso())
            )
        eventos.append(
            Evento(None if _ignorar(config, entrada) else entrada, cursor=proximo_cursor)
        )
    return eventos


def _banco_consulta(workflow_id, config, estado, conexao, dialeto, limite, amostra):
    sql = bancos.consulta_somente_leitura(str(config.get("sql") or ""))
    chave = str(config.get("chave") or "id").strip()
    linhas = bancos.executar_sql(
        conexao, dialeto, sql, limite=AMOSTRAS if amostra else bancos.LIMITE_MAXIMO
    )
    return _por_chave(workflow_id, config, estado, linhas, chave, limite, amostra)


def _por_chave(workflow_id, config, estado, linhas, chave, limite, amostra) -> list[Evento]:
    """Dispara para linhas novas ou alteradas, identificadas por ``chave``."""
    if amostra:
        return [Evento(_para_entrada(linha)) for linha in linhas[:AMOSTRAS]]
    pares = [(str(_pegar(linha, chave)), _hash(linha)) for linha in linhas]
    if not estado.get("iniciado"):
        db.salvar_cursor_gatilho(workflow_id, {"base": len(pares)})
        if not _ligado(config.get("processar_existentes")):
            db.marcar_vistos_gatilho(workflow_id, pares)
            return []
    vistos = db.vistos_do_gatilho(workflow_id, [par[0] for par in pares])
    eventos: list[Evento] = []
    for linha, (id_linha, assinatura_linha) in zip(linhas, pares, strict=True):
        if vistos.get(id_linha) == assinatura_linha:
            continue
        entrada = _para_entrada(linha)
        entrada["_novo"] = id_linha not in vistos
        eventos.append(
            Evento(
                None if _ignorar(config, entrada) else entrada, visto=(id_linha, assinatura_linha)
            )
        )
        if len(eventos) >= limite:
            break
    return eventos


# --------------------------------------------------------------------------- planilha


def _ler_planilha(config: dict[str, Any]) -> list[dict[str, Any]]:
    from .connectors import _excel, _google_sheets

    fonte = str(config.get("fonte") or "google_sheets")
    if fonte == "excel":
        lido = _excel({"acao": "ler", "caminho": config.get("arquivo"), "aba": config.get("aba")})
        return [dict(linha) for linha in lido.get("linhas", [])]
    valores = _google_sheets(
        {
            "acao": "read",
            "credencial": config.get("credencial"),
            "spreadsheet_id": config.get("spreadsheet_id"),
            "range": config.get("range") or "A:Z",
        }
    ).get("valores", [])
    if not valores:
        return []
    cabecalho = [str(item).strip() for item in valores[0]]
    return [
        {
            coluna: (linha[i] if i < len(linha) else "")
            for i, coluna in enumerate(cabecalho)
            if coluna
        }
        for linha in valores[1:]
    ]


def _coletar_planilha(
    workflow_id: str, config: dict[str, Any], estado: dict[str, Any], *, amostra: bool = False
) -> list[Evento]:
    modo = str(config.get("modo") or "nova_linha")
    if modo not in MODOS_PLANILHA:
        raise ValueError(f"Modo de gatilho desconhecido: {modo}")
    linhas = [
        linha for linha in _ler_planilha(config) if any(v not in (None, "") for v in linha.values())
    ]
    for indice, linha in enumerate(linhas):
        linha["_linha"] = indice + 2
    if modo == "linha_alterada":
        chave = str(config.get("chave") or "").strip()
        if not chave:
            raise ValueError("Informe a coluna-chave da planilha (ex.: id ou e-mail).")
        sem_numero = [{k: v for k, v in linha.items() if k != "_linha"} for linha in linhas]
        eventos = _por_chave(
            workflow_id, config, estado, sem_numero, chave, _limite(config), amostra
        )
        return eventos
    if amostra:
        return [Evento(_para_entrada(linha)) for linha in reversed(linhas[-AMOSTRAS:])]
    total = len(linhas)
    if not estado.get("iniciado"):
        inicio = 0 if _ligado(config.get("processar_existentes")) else total
        db.salvar_cursor_gatilho(workflow_id, inicio)
        estado["cursor"] = inicio
    cursor = _inteiro(estado.get("cursor"), 0, 0, 10**9)
    if total < cursor:  # linhas apagadas: recomeça do fim atual
        db.salvar_cursor_gatilho(workflow_id, total)
        return []
    eventos = []
    for indice in range(cursor, min(total, cursor + _limite(config))):
        entrada = _para_entrada(linhas[indice])
        eventos.append(Evento(None if _ignorar(config, entrada) else entrada, cursor=indice + 1))
    return eventos


# --------------------------------------------------------------------------- e-mail

LIMITE_ANEXO = 5 * 1024 * 1024  # por anexo; maiores são ignorados (e contados)
LIMITE_TEXTO_EMAIL = 2000


def _extensoes(config: dict[str, Any]) -> tuple[str, ...]:
    bruto = str(config.get("extensoes") or "").replace(";", ",").replace(" ", ",")
    return tuple(
        "." + parte.strip().lower().lstrip(".") for parte in bruto.split(",") if parte.strip()
    )


def _uids(imap: Any, criterio: str) -> list[int]:
    status, dados = imap.uid("search", None, criterio)
    if status != "OK":
        raise ValueError("Falha ao pesquisar mensagens no IMAP.")
    return sorted({int(parte) for parte in (dados[0] or b"").split() if parte.isdigit()})


def _uidvalidity(imap: Any) -> str:
    _, dados = imap.response("UIDVALIDITY")
    valor = (dados or [b""])[0] or b""
    return valor.decode() if isinstance(valor, bytes) else str(valor)


def _mensagem_sem_marcar(imap: Any, uid: int) -> Any:
    """Baixa a mensagem sem marcá-la como lida (BODY.PEEK)."""
    import email
    from email import policy

    status, dados = imap.uid("fetch", str(uid), "(BODY.PEEK[])")
    if status != "OK":
        raise ValueError(f"Mensagem UID {uid} não encontrada.")
    bruto = next((item[1] for item in dados or [] if isinstance(item, tuple)), None)
    if not bruto:
        return None
    return email.message_from_bytes(bruto, policy=policy.default)


def _entrada_email(config: dict[str, Any], msg: Any, uid: int) -> dict[str, Any] | None:
    """Entrada do fluxo, ou ``None`` se o e-mail não passa nos filtros/anexos."""
    from .connectors import _anexos_email, _cabecalho, _corpo_email, _email_resumo

    remetente = str(config.get("remetente") or "").strip().lower()
    assunto = str(config.get("assunto_contem") or "").strip().lower()
    if remetente and remetente not in _cabecalho(msg, "From").lower():
        return None
    if assunto and assunto not in _cabecalho(msg, "Subject").lower():
        return None
    extensoes = _extensoes(config)
    anexos, grandes = [], 0
    for anexo in _anexos_email(msg):
        if extensoes and not anexo["nome"].lower().endswith(extensoes):
            continue
        if anexo["tamanho"] > LIMITE_ANEXO:
            grandes += 1
            continue
        anexos.append(
            {
                "nome": anexo["nome"],
                "mime": anexo["mime"],
                "tamanho": anexo["tamanho"],
                "conteudo": base64.b64encode(anexo["dados"]).decode("ascii"),
            }
        )
    if not anexos and _ligado(config.get("so_com_anexo", True)):
        return None
    resumo = _email_resumo(msg, uid, 0, "")
    return {
        "uid": uid,
        "de": resumo["de"],
        "para": resumo["para"],
        "assunto": resumo["assunto"],
        "data": resumo["data"],
        "texto": _corpo_email(msg)["texto"][:LIMITE_TEXTO_EMAIL],
        "anexos": anexos,
        "total_anexos": len(anexos),
        "anexos_ignorados_por_tamanho": grandes,
    }


def _coletar_email(
    workflow_id: str, config: dict[str, Any], estado: dict[str, Any], *, amostra: bool = False
) -> list[Evento]:
    from .connectors import _email_credencial, _imap_conectar, _imap_pasta

    marcar = _ligado(config.get("marcar_lido", True)) and not amostra
    imap = _imap_conectar(_email_credencial(config))
    try:
        _imap_pasta(imap, config.get("pasta"), readonly=not marcar)
        if amostra:
            for uid in reversed(_uids(imap, "ALL")[-AMOSTRAS:]):
                msg = _mensagem_sem_marcar(imap, uid)
                entrada = _entrada_email(config, msg, uid) if msg is not None else None
                if entrada:
                    return [Evento(entrada)]
            return []
        validade = _uidvalidity(imap)
        cursor = estado.get("cursor") if isinstance(estado.get("cursor"), dict) else {}
        if not estado.get("iniciado") or cursor.get("validade") != validade:
            todos = _uids(imap, "ALL")
            base = todos[-1] if todos else 0
            if _ligado(config.get("processar_existentes")) and not estado.get("iniciado"):
                nao_lidos = _uids(imap, "UNSEEN")
                base = nao_lidos[0] - 1 if nao_lidos else base
            db.salvar_cursor_gatilho(workflow_id, {"validade": validade, "uid": base})
            cursor = {"validade": validade, "uid": base}
            if base == (todos[-1] if todos else 0):
                return []
        ultimo = int(cursor.get("uid") or 0)
        novos = [uid for uid in _uids(imap, f"UID {ultimo + 1}:*") if uid > ultimo]
        eventos = []
        for uid in novos[: _limite(config)]:
            msg = _mensagem_sem_marcar(imap, uid)
            entrada = _entrada_email(config, msg, uid) if msg is not None else None
            if entrada and marcar:
                imap.uid("store", str(uid), "+FLAGS", "(\\Seen)")
            eventos.append(Evento(entrada, cursor={"validade": validade, "uid": uid}))
        return eventos
    finally:
        imap.logout()


# --------------------------------------------------------------------------- motor


def coletar(
    tipo: str,
    workflow_id: str,
    config: dict[str, Any],
    estado: dict[str, Any],
    *,
    amostra: bool = False,
) -> list[Evento]:
    if tipo == "gatilho_banco":
        return _coletar_banco(workflow_id, config, estado, amostra=amostra)
    if tipo == "gatilho_planilha":
        return _coletar_planilha(workflow_id, config, estado, amostra=amostra)
    if tipo == "gatilho_email":
        return _coletar_email(workflow_id, config, estado, amostra=amostra)
    raise ValueError(f"Gatilho de dados desconhecido: {tipo}")


def amostra(tipo: str, config: dict[str, Any]) -> dict[str, Any]:
    """Registro mais recente que o gatilho aceitaria; usado ao rodar o fluxo à mão."""
    eventos = [evento for evento in coletar(tipo, "", config, {}, amostra=True) if evento.entrada]
    if not eventos:
        if tipo == "gatilho_email":
            raise ValueError(
                "Nenhum dos últimos e-mails da pasta passa nos filtros (anexo, remetente, "
                "assunto) para usar como amostra."
            )
        raise ValueError("O gatilho não encontrou nenhum registro para usar como amostra.")
    aceitos = [evento.entrada for evento in eventos if not _ignorar(config, evento.entrada)]
    return aceitos[0] if aceitos else eventos[0].entrada


def no_sentinela(workflow: dict[str, Any]) -> tuple[str, str, dict[str, Any]] | None:
    from .engine import _no_inicial, _parsear

    nos, arestas = _parsear(workflow.get("grafo") or {})
    inicial = _no_inicial(nos, arestas)
    if not inicial or nos[inicial]["tipo"] not in TIPOS_SENTINELA:
        return None
    no = nos[inicial]
    return inicial, no["tipo"], dict(no["config"] or {})


def _proxima(config: dict[str, Any], base: datetime | None = None) -> str:
    momento = (base or datetime.now(UTC)) + timedelta(minutes=intervalo_minutos(config))
    return momento.isoformat(timespec="seconds")


def _processar(workflow: dict[str, Any], tipo: str, config: dict[str, Any], estado: dict) -> dict:
    from .engine import executar_workflow

    resultado = {"disparos": 0, "erros": 0, "ignorados": 0, "erro": None}
    eventos = coletar(tipo, workflow["id"], config, estado)
    for evento in eventos:
        if evento.entrada is not None:
            execucao = executar_workflow(
                workflow, entrada=evento.entrada, gatilho=ROTULOS_GATILHO[tipo]
            )
            resultado["disparos"] += 1
            if execucao.get("status") == "erro":
                resultado["erros"] += 1
                resultado["erro"] = execucao.get("erro")
        else:
            resultado["ignorados"] += 1
        # Avança mesmo com erro na execução: o erro fica no histórico e não trava a fila.
        if evento.cursor is not _SEM_CURSOR:
            db.salvar_cursor_gatilho(workflow["id"], evento.cursor)
        if evento.visto:
            db.marcar_vistos_gatilho(workflow["id"], [evento.visto])
    return resultado


def verificar_gatilhos(workflow_id: str | None = None) -> dict[str, int]:
    """Verifica os gatilhos devidos (ou só ``workflow_id``, na hora)."""
    contadores = {"verificados": 0, "disparos": 0, "erros": 0, "fora_da_janela": 0}
    # Na volta do agendador não espera; pedido manual aguarda a volta em curso terminar.
    livre = _trava.acquire(timeout=30) if workflow_id else _trava.acquire(blocking=False)
    if not livre:
        return contadores
    try:
        agora = datetime.now(UTC)
        ativos: set[str] = set()
        for workflow in db.listar_workflows():
            if workflow_id and workflow["id"] != workflow_id:
                continue
            achado = no_sentinela(workflow)
            if not achado:
                if db.obter_gatilho(workflow["id"]):
                    db.apagar_gatilho(workflow["id"])
                continue
            if not workflow.get("ativo") and not workflow_id:
                continue
            no_id, tipo, config = achado
            ativos.add(workflow["id"])
            estado = db.sincronizar_gatilho(
                workflow["id"],
                no_id,
                tipo,
                assinatura(tipo, config),
                agora.isoformat(timespec="seconds"),
            )
            devido = estado["proxima_verificacao"] <= agora.isoformat(timespec="seconds")
            if not workflow_id and not devido:
                continue
            if not db.reservar_gatilho(
                workflow["id"], estado["proxima_verificacao"], _proxima(config, agora)
            ):
                continue
            contadores["verificados"] += 1
            try:
                if not workflow_id and not dentro_da_janela(config, agora):
                    contadores["fora_da_janela"] += 1
                    continue
                resultado = _processar(workflow, tipo, config, estado)
            except Exception as exc:  # noqa: BLE001 - erro vira estado visível na tela
                logger.warning("[gatilhos] %s: %s", workflow["nome"], exc)
                db.registrar_verificacao_gatilho(workflow["id"], erros=1, erro=str(exc)[:500])
                contadores["erros"] += 1
                continue
            db.registrar_verificacao_gatilho(
                workflow["id"],
                disparos=resultado["disparos"],
                erros=resultado["erros"],
                erro=resultado["erro"],
            )
            contadores["disparos"] += resultado["disparos"]
            contadores["erros"] += resultado["erros"]
        return contadores
    finally:
        _trava.release()


def resumo(tipo: str, config: dict[str, Any]) -> str:
    if tipo == "gatilho_email":
        extensoes = ", ".join(_extensoes(config)) or "qualquer anexo"
        filtro = f" de {config['remetente']}" if config.get("remetente") else ""
        return f"e-mail{filtro} em {config.get('pasta') or 'INBOX'} · {extensoes}"
    if tipo == "gatilho_planilha":
        fonte = "Excel" if config.get("fonte") == "excel" else "Google Sheets"
        modo = "linha alterada" if config.get("modo") == "linha_alterada" else "nova linha"
        return f"{fonte} · {modo}"
    modo = str(config.get("modo") or "novo_registro")
    tabela = config.get("tabela") or "consulta"
    textos = {
        "novo_registro": f"novo registro em {tabela}",
        "registro_alterado": (
            f"{tabela}: {config.get('coluna_observada')} mudou"
            if config.get("coluna_observada")
            else f"registro alterado em {tabela}"
        ),
        "sem_atividade": f"{config.get('dias_sem_atividade') or 90} dias sem atividade em {tabela}",
        "consulta": "consulta personalizada",
        "agenda": f"{tabela}: agenda {config.get('expressao_cron') or ''}".strip(),
        "prazo": (
            f"{tabela}: {config.get('prazo_quantidade') or 1} "
            f"{config.get('prazo_unidade') or 'dias'} "
            f"{'antes de' if (config.get('prazo_quando') or 'antes') == 'antes' else 'depois de'} "
            f"{config.get('coluna_data') or 'data'}"
        ),
    }
    return textos.get(modo, modo)


def listar_status() -> list[dict[str, Any]]:
    itens = []
    for workflow in db.listar_workflows():
        achado = no_sentinela(workflow)
        if not achado:
            continue
        _, tipo, config = achado
        estado = db.obter_gatilho(workflow["id"]) or {}
        itens.append(
            {
                "workflow_id": workflow["id"],
                "workflow_nome": workflow["nome"],
                "ativo": bool(workflow.get("ativo")),
                "tipo": tipo,
                "resumo": resumo(tipo, config),
                "intervalo_minutos": intervalo_minutos(config),
                "janela_envio": str(config.get("janela_envio") or ""),
                "iniciado": bool(estado.get("iniciado")),
                "ultima_verificacao": estado.get("ultima_verificacao"),
                "proxima_verificacao": estado.get("proxima_verificacao"),
                "ultimo_erro": estado.get("ultimo_erro"),
                "disparos": estado.get("disparos", 0),
                "erros": estado.get("erros", 0),
            }
        )
    return itens


def reiniciar(workflow_id: str) -> bool:
    return db.reiniciar_gatilho(workflow_id, datetime.now(UTC).isoformat(timespec="seconds"))


# --------------------------------------------------------------------------- catálogo


def _campo(nome: str, rotulo: str, tipo: str = "text", **extra: Any) -> dict[str, Any]:
    return bancos._campo(nome, rotulo, tipo, **extra)


_SO_BANCO = {"modo": ["novo_registro", "registro_alterado", "sem_atividade", "prazo", "agenda"]}

_CAMPOS_COMUNS = [
    _campo(
        "ignorar_sem",
        "Ignorar registros sem",
        "coluna",
        placeholder="email",
        ajuda="Opcional: pula registros com esta coluna vazia (ex.: sem e-mail).",
    ),
    _campo(
        "processar_existentes",
        "Processar também o que já existe",
        "checkbox",
        padrao=False,
        ajuda="Desligado: só reage ao que aparecer depois de ativar o fluxo.",
    ),
    _campo("intervalo_minutos", "Verificar a cada (min)", "number", padrao=5),
    _campo(
        "janela_envio",
        "Só disparar entre",
        placeholder="09:00-20:00",
        ajuda="Opcional: fora do horário o gatilho espera (bom para mensagens a clientes).",
    ),
    _campo("limite", "Máximo por verificação", "number", padrao=LIMITE_PADRAO),
]

CONECTOR_BANCO: dict[str, Any] = {
    "tipo": "gatilho_banco",
    "nome": "Banco de dados",
    "categoria": "Gatilhos",
    "conjunto": "Gatilhos",
    "icone": "⛁",
    "cor": "#1FA463",
    "descricao": "Dispara o fluxo a cada registro novo, alterado ou inativo numa tabela.",
    "docs": "",
    "entradas": 0,
    "saidas": 1,
    "credencial_tipo": "banco",
    "modelo_credencial": bancos.MODELO_CREDENCIAL,
    "logo": "/static/img/logos/banco.svg",
    "campos": [
        _campo("credencial", "Conexão do banco", "credencial", obrigatorio=True),
        _campo(
            "modo",
            "Quando disparar",
            "select",
            opcoes=MODOS_BANCO,
            padrao="novo_registro",
            ajuda=(
                "novo_registro: linha nova · registro_alterado: linha atualizada · "
                "sem_atividade: X dias sem nova linha (ex.: sem comprar) · prazo: a data está "
                "chegando ou já passou (ex.: fatura vence em 3 dias) · agenda: envia para a "
                "lista no horário (ex.: informativo todo dia 5) · consulta: SELECT próprio"
            ),
        ),
        _campo(
            "tabela",
            "Tabela vigiada",
            "tabela",
            placeholder="pedidos",
            obrigatorio=True,
            mostrar_se=_SO_BANCO,
        ),
        _campo(
            "coluna_controle",
            "Coluna que só cresce",
            "coluna",
            placeholder="id",
            padrao="id",
            ajuda="Id autoincremento ou data de criação.",
            mostrar_se={"modo": ["novo_registro"]},
        ),
        _campo(
            "coluna_data",
            "Coluna de data",
            "coluna",
            placeholder="atualizado_em",
            padrao="atualizado_em",
            ajuda=(
                "Alterado: data da última atualização. Sem atividade: data do pedido. "
                "Prazo: a data vigiada (vencimento, entrega, horário marcado)."
            ),
            mostrar_se={"modo": ["registro_alterado", "sem_atividade", "prazo"]},
        ),
        _campo(
            "chave",
            "Coluna-chave",
            "coluna",
            placeholder="id",
            padrao="id",
            mostrar_se={"modo": ["registro_alterado", "prazo", "agenda", "consulta"]},
        ),
        _campo(
            "expressao_cron",
            "Quando enviar (cron)",
            placeholder="0 9 5 * *",
            ajuda="minuto hora dia mês dia-da-semana. Ex.: 0 9 5 * * = todo dia 5 às 9h; "
            "0 8 * * seg = toda segunda às 8h.",
            mostrar_se={"modo": ["agenda"]},
        ),
        _campo(
            "prazo_quando",
            "A data",
            "select",
            opcoes=["antes", "depois"],
            padrao="antes",
            ajuda="antes: está chegando (lembrete) · depois: já passou (cobrança, pesquisa).",
            mostrar_se={"modo": ["prazo"]},
        ),
        _campo(
            "prazo_quantidade", "Quanto tempo", "number", padrao=1, mostrar_se={"modo": ["prazo"]}
        ),
        _campo(
            "prazo_unidade",
            "Unidade",
            "select",
            opcoes=["dias", "horas", "minutos"],
            padrao="dias",
            mostrar_se={"modo": ["prazo"]},
        ),
        _campo(
            "filtro_coluna",
            "Só quando a coluna",
            "coluna",
            placeholder="status",
            ajuda="Opcional: filtra por uma coluna (ex.: status = aberto).",
            mostrar_se={"modo": ["novo_registro", "registro_alterado", "prazo", "agenda"]},
        ),
        _campo(
            "filtro_valor",
            "for igual a",
            placeholder="aberto",
            mostrar_se={"modo": ["novo_registro", "registro_alterado", "prazo", "agenda"]},
        ),
        _campo(
            "coluna_observada",
            "Só quando esta coluna mudar",
            "coluna",
            placeholder="status",
            ajuda="Opcional. O valor anterior chega em {{ entrada._anterior }}.",
            mostrar_se={"modo": ["registro_alterado"]},
        ),
        _campo(
            "coluna_referencia",
            "Coluna do cliente",
            "coluna",
            placeholder="cliente_id",
            padrao="cliente_id",
            mostrar_se={"modo": ["sem_atividade"]},
        ),
        _campo(
            "dias_sem_atividade",
            "Dias sem atividade",
            "number",
            padrao=90,
            mostrar_se={"modo": ["sem_atividade"]},
        ),
        _campo(
            "tabela_detalhes",
            "Tabela de clientes",
            "tabela",
            placeholder="clientes",
            ajuda="Opcional: junta os dados do cliente (nome, e-mail, telefone).",
            mostrar_se={"modo": ["sem_atividade"]},
        ),
        _campo(
            "coluna_detalhes",
            "Id na tabela de clientes",
            "coluna",
            placeholder="id",
            padrao="id",
            tabela_campo="tabela_detalhes",
            mostrar_se={"modo": ["sem_atividade"]},
        ),
        _campo(
            "sql",
            "Consulta (SELECT)",
            "textarea",
            placeholder="SELECT id, nome, email FROM clientes WHERE vip = 1",
            ajuda="Dispara para cada linha nova ou alterada desta consulta.",
            mostrar_se={"modo": ["consulta"]},
        ),
        *_CAMPOS_COMUNS,
    ],
}

CONECTOR_PLANILHA: dict[str, Any] = {
    "tipo": "gatilho_planilha",
    "nome": "Planilha",
    "categoria": "Gatilhos",
    "conjunto": "Gatilhos",
    "icone": "▦",
    "cor": "#1FA463",
    "descricao": "Dispara o fluxo a cada linha nova ou alterada no Google Sheets ou Excel.",
    "docs": "https://developers.google.com/sheets/api/reference/rest",
    "entradas": 0,
    "saidas": 1,
    "credencial_tipo": "google",
    "logo": "/static/img/logos/googlesheets.svg",
    "campos": [
        _campo(
            "fonte", "Fonte", "select", opcoes=["google_sheets", "excel"], padrao="google_sheets"
        ),
        _campo(
            "credencial",
            "Conta de serviço Google",
            "credencial",
            obrigatorio=True,
            mostrar_se={"fonte": ["google_sheets"]},
        ),
        _campo(
            "spreadsheet_id",
            "Spreadsheet ID",
            obrigatorio=True,
            mostrar_se={"fonte": ["google_sheets"]},
        ),
        _campo(
            "range",
            "Intervalo",
            placeholder="Clientes!A:Z",
            padrao="A:Z",
            ajuda="A primeira linha é o cabeçalho.",
            mostrar_se={"fonte": ["google_sheets"]},
        ),
        _campo(
            "arquivo",
            "Arquivo .xlsx",
            placeholder="planilhas/clientes.xlsx",
            obrigatorio=True,
            ajuda="Dentro de data/output. A primeira linha é o cabeçalho.",
            mostrar_se={"fonte": ["excel"]},
        ),
        _campo("aba", "Aba", placeholder="Planilha1", mostrar_se={"fonte": ["excel"]}),
        _campo("modo", "Quando disparar", "select", opcoes=MODOS_PLANILHA, padrao="nova_linha"),
        _campo(
            "chave",
            "Coluna-chave",
            placeholder="email",
            ajuda="Identifica a linha para saber se ela mudou.",
            mostrar_se={"modo": ["linha_alterada"]},
        ),
        *_CAMPOS_COMUNS,
    ],
}

CONECTOR_EMAIL: dict[str, Any] = {
    "tipo": "gatilho_email",
    "nome": "E-mail com anexo",
    "categoria": "Gatilhos",
    "conjunto": "Gatilhos",
    "icone": "✉",
    "cor": "#1FA463",
    "descricao": "Dispara o fluxo a cada e-mail novo (IMAP), com os anexos para usar nos passos.",
    "docs": "https://datatracker.ietf.org/doc/html/rfc9051",
    "entradas": 0,
    "saidas": 1,
    "credencial_tipo": "smtp",
    "logo": "/static/img/logos/email.svg",
    "campos": [
        _campo(
            "credencial",
            "Conta de e-mail (IMAP)",
            "credencial",
            obrigatorio=True,
            ajuda="Credencial de e-mail com imap_host, usuário e senha (de app).",
        ),
        _campo("pasta", "Pasta", placeholder="INBOX", padrao="INBOX"),
        _campo(
            "extensoes",
            "Extensões dos anexos",
            placeholder=".xml, .pdf",
            padrao=".xml",
            ajuda="Só esses anexos entram (vazio = todos). Cada anexo vem em base64.",
        ),
        _campo(
            "so_com_anexo",
            "Só e-mails com esses anexos",
            "checkbox",
            padrao=True,
            ajuda="Desligado: todo e-mail novo dispara, com ou sem anexo.",
        ),
        _campo("remetente", "Remetente contém", placeholder="@fornecedor.com.br"),
        _campo("assunto_contem", "Assunto contém", placeholder="nota fiscal"),
        _campo(
            "marcar_lido",
            "Marcar como lido",
            "checkbox",
            padrao=True,
            ajuda="Marca só os e-mails que dispararam o fluxo.",
        ),
        _campo(
            "processar_existentes",
            "Processar também os não lidos que já estão lá",
            "checkbox",
            padrao=False,
            ajuda="Desligado: só reage aos e-mails que chegarem depois de ativar o fluxo.",
        ),
        _campo("intervalo_minutos", "Verificar a cada (min)", "number", padrao=5),
        _campo(
            "janela_envio",
            "Só disparar entre",
            placeholder="08:00-18:00",
            ajuda="Opcional: fora do horário o gatilho espera.",
        ),
        _campo("limite", "Máximo por verificação", "number", padrao=LIMITE_PADRAO),
    ],
}

CONECTORES = [CONECTOR_BANCO, CONECTOR_PLANILHA, CONECTOR_EMAIL]
