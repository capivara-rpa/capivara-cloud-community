from __future__ import annotations

import logging
import re
import threading
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import db
from .config import AGENDADOR_ATIVO, FUSO, INTERVALO_AGENDADOR
from .engine import executar_workflow

logger = logging.getLogger(__name__)

DIAS_SEMANA = {
    "seg": 0,
    "ter": 1,
    "qua": 2,
    "qui": 3,
    "sex": 4,
    "sab": 5,
    "dom": 6,
}

try:
    FUSO_LOCAL = ZoneInfo(FUSO)
except (ZoneInfoNotFoundError, ValueError):
    FUSO_LOCAL = ZoneInfo("UTC")

_parar = threading.Event()
_thread: threading.Thread | None = None


def _intervalo_segundos(expressao: str) -> int:
    encontrado = re.fullmatch(r"(\d+)\s*([smhd]?)", expressao.strip().lower())
    if not encontrado:
        raise ValueError("Use intervalo como 15m, 1h, 30s ou 1d.")
    quantidade = int(encontrado.group(1))
    fator = {"s": 1, "m": 60, "h": 3600, "d": 86400}[encontrado.group(2) or "m"]
    segundos = quantidade * fator
    if segundos < 1:
        raise ValueError("O intervalo deve ser maior que zero.")
    if segundos > 86400 * 365:
        raise ValueError("O intervalo máximo é 365 dias.")
    return segundos


def _hora_diaria(expressao: str) -> time:
    encontrado = re.fullmatch(r"(\d{1,2}):([0-5]\d)", expressao.strip())
    if not encontrado or int(encontrado.group(1)) > 23:
        raise ValueError("Use um horário válido no formato HH:MM.")
    return time(int(encontrado.group(1)), int(encontrado.group(2)))


def _campo_cron(
    valor: str,
    minimo: int,
    maximo: int,
    nomes: dict[str, int] | None = None,
) -> set[int]:
    def numero(texto: str) -> int:
        if nomes and texto.lower() in nomes:
            return nomes[texto.lower()]
        try:
            return int(texto)
        except ValueError as exc:
            raise ValueError(f"Valor inválido no cron: {texto!r}") from exc

    valores: set[int] = set()
    for parte in valor.split(","):
        if parte == "*":
            valores.update(range(minimo, maximo + 1))
            continue
        passo = 1
        if parte.startswith("*/"):
            try:
                passo = int(parte[2:])
            except ValueError as exc:
                raise ValueError(f"Passo inválido no cron: {parte!r}") from exc
            if passo < 1:
                raise ValueError(f"Passo inválido no cron: {parte!r}")
            valores.update(range(minimo, maximo + 1, passo))
            continue
        if "-" in parte:
            inicio_texto, fim_texto = parte.split("-", 1)
            inicio, fim = numero(inicio_texto), numero(fim_texto)
            if inicio > fim:
                raise ValueError(f"Intervalo inválido no cron: {parte!r}")
            valores.update(range(inicio, fim + 1))
            continue
        valores.add(numero(parte))

    if any(valor < minimo or valor > maximo for valor in valores):
        raise ValueError(f"Campo do cron fora do intervalo {minimo}-{maximo}: {valor!r}")
    return valores


def _campos_cron(expressao: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    partes = expressao.split()
    if len(partes) != 5:
        raise ValueError("Cron deve ter 5 campos: minuto hora dia mês dia-da-semana.")
    minutos = _campo_cron(partes[0], 0, 59)
    horas = _campo_cron(partes[1], 0, 23)
    dias = _campo_cron(partes[2], 1, 31)
    meses = _campo_cron(partes[3], 1, 12)
    semana = _campo_cron(partes[4], 0, 7, DIAS_SEMANA)
    semana = {0 if dia == 7 else dia for dia in semana}
    return minutos, horas, dias, meses, semana


def validar_expressao(tipo: str, expressao: str) -> str:
    """Valida a expressão e devolve a forma normalizada."""
    valor = expressao.strip()
    if not valor:
        raise ValueError("Informe a expressão do agendamento.")
    if tipo == "intervalo":
        _intervalo_segundos(valor)
        return valor
    if tipo == "diario":
        _hora_diaria(valor)
        return _hora_diaria(valor).strftime("%H:%M")
    if tipo == "cron":
        _campos_cron(valor)
        return " ".join(valor.split())
    raise ValueError("Tipo de agendamento inválido.")


def _proxima_cron(
    momento: datetime,
    campos: tuple[set[int], set[int], set[int], set[int], set[int]],
) -> datetime:
    minutos, horas, dias, meses, semana = campos
    horarios = sorted(hora * 60 + minuto for hora in horas for minuto in minutos)
    for deslocamento in range(367):
        dia = (momento.date() + timedelta(days=deslocamento))
        if dia.month not in meses or dia.day not in dias or dia.weekday() not in semana:
            continue
        for total in horarios:
            candidato = datetime.combine(
                dia,
                time(total // 60, total % 60),
                tzinfo=FUSO_LOCAL,
            )
            if candidato > momento:
                return candidato
    raise ValueError("Nenhuma data futura encontrada para este cron.")


CONGELAMENTO_DATA = "data"
CONGELAMENTO_SEMANAL = "semanal"
CONGELAMENTO_TIPOS = (CONGELAMENTO_DATA, CONGELAMENTO_SEMANAL)


def _hhmm(valor: str | None, campo: str) -> str:
    texto = str(valor or "").strip()
    if not re.fullmatch(r"\d{1,2}:\d{2}", texto):
        raise ValueError(f"{campo} deve estar no formato HH:MM.")
    hora, minuto = (int(parte) for parte in texto.split(":"))
    if not (0 <= hora < 24 and 0 <= minuto < 60):
        raise ValueError(f"{campo} inválido.")
    return f"{hora:02d}:{minuto:02d}"


def _local(quando: datetime) -> datetime:
    if quando.tzinfo is None:
        return quando.replace(tzinfo=FUSO_LOCAL)
    return quando.astimezone(FUSO_LOCAL)


def _janela_do_congelamento(
    item: dict[str, Any], dia: date
) -> tuple[datetime, datetime] | None:
    if item["tipo"] == CONGELAMENTO_DATA:
        if str(item.get("data") or "") != dia.isoformat():
            return None
    elif item["tipo"] == CONGELAMENTO_SEMANAL:
        if int(item.get("dia_semana") or 0) != dia.isoweekday():
            return None
    else:
        return None

    inicio = datetime.combine(dia, _hora_diaria(item["hora_inicio"]), tzinfo=FUSO_LOCAL)
    fim = datetime.combine(dia, _hora_diaria(item["hora_fim"]), tzinfo=FUSO_LOCAL)
    if fim <= inicio:
        fim += timedelta(days=1)
    return inicio, fim


def _janelas_ativas(quando: datetime) -> list[tuple[dict[str, Any], datetime, datetime]]:
    local = _local(quando)
    janelas = []
    for item in db.listar_congelamentos(apenas_ativos=True):
        for dia in (local.date(), local.date() - timedelta(days=1)):
            janela = _janela_do_congelamento(item, dia)
            if janela and janela[0] <= local < janela[1]:
                janelas.append((item, janela[0], janela[1]))
                break
    return janelas


def congelamento_ativo(quando: datetime | None = None) -> dict[str, Any] | None:
    """Janela de congelamento que cobre ``quando`` (ou agora)."""
    janelas = _janelas_ativas(quando or datetime.now(UTC))
    if not janelas:
        return None
    item, inicio, fim = max(janelas, key=lambda janela: janela[2])
    ativo = dict(item)
    ativo["inicio"] = inicio.isoformat(timespec="minutes")
    ativo["fim"] = fim.isoformat(timespec="minutes")
    return ativo


def _fim_do_congelamento(quando: datetime) -> datetime | None:
    janelas = _janelas_ativas(quando)
    return max((janela[2] for janela in janelas), default=None)


def _proximo_candidato(tipo: str, expressao: str, momento: datetime) -> datetime:
    if tipo == "intervalo":
        return momento + timedelta(seconds=_intervalo_segundos(expressao))
    local = momento.astimezone(FUSO_LOCAL)
    if tipo == "diario":
        alvo = datetime.combine(local.date(), _hora_diaria(expressao), tzinfo=FUSO_LOCAL)
        proximo = alvo if alvo > local else alvo + timedelta(days=1)
    elif tipo == "cron":
        proximo = _proxima_cron(local, _campos_cron(expressao))
    else:
        raise ValueError("Tipo de agendamento inválido.")
    return proximo.astimezone(UTC)


def proxima_execucao(
    tipo: str,
    expressao: str,
    *,
    agora: datetime | None = None,
) -> str:
    """Calcula a próxima execução (ISO UTC), pulando congelamentos."""
    momento = agora or datetime.now(UTC)
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=UTC)
    momento = _proximo_candidato(tipo, expressao, momento)
    for _ in range(60 * 24 * 366):
        fim = _fim_do_congelamento(momento)
        if fim is None:
            return momento.isoformat(timespec="seconds")
        momento = _proximo_candidato(tipo, expressao, fim)
    raise ValueError("Não foi possível calcular a próxima execução fora do congelamento.")


def _reagendar_agendamentos_congelados() -> int:
    reagendados = 0
    agora_dt = datetime.now(UTC)
    for agendamento in db.listar_agendamentos():
        if not agendamento.get("ativo") or not agendamento.get("proxima_execucao"):
            continue
        original = agendamento["proxima_execucao"]
        try:
            proxima = datetime.fromisoformat(original)
            if proxima.tzinfo is None:
                proxima = proxima.replace(tzinfo=UTC)
            fim = _fim_do_congelamento(proxima)
            if fim is None:
                continue
            seguinte = proxima_execucao(
                agendamento["tipo"],
                agendamento["expressao"],
                agora=max(fim, agora_dt),
            )
            if db.pular_agendamento(agendamento["id"], original, seguinte):
                reagendados += 1
        except (ValueError, TypeError):
            logger.warning(
                "[congelamento] não foi possível reagendar %s", agendamento["id"]
            )
    return reagendados


def validar_congelamento(
    *,
    nome: str,
    tipo: str,
    hora_inicio: str,
    hora_fim: str,
    data: str | None = None,
    dia_semana: int | None = None,
) -> dict[str, Any]:
    nome_limpo = str(nome or "").strip()
    if not nome_limpo:
        raise ValueError("Informe um nome para a janela.")
    if len(nome_limpo) > 120:
        raise ValueError("O nome da janela deve ter até 120 caracteres.")
    if tipo not in CONGELAMENTO_TIPOS:
        raise ValueError("Tipo de congelamento inválido.")
    if tipo == CONGELAMENTO_DATA:
        try:
            dia = date.fromisoformat(str(data or ""))
        except ValueError as exc:
            raise ValueError("Informe uma data válida (AAAA-MM-DD).") from exc
        return {
            "nome": nome_limpo,
            "tipo": tipo,
            "data": dia.isoformat(),
            "dia_semana": None,
            "hora_inicio": _hhmm(hora_inicio, "Hora de início"),
            "hora_fim": _hhmm(hora_fim, "Hora de fim"),
        }
    if not isinstance(dia_semana, int) or not 1 <= dia_semana <= 7:
        raise ValueError("Escolha um dia da semana entre 1 (seg) e 7 (dom).")
    return {
        "nome": nome_limpo,
        "tipo": tipo,
        "data": None,
        "dia_semana": dia_semana,
        "hora_inicio": _hhmm(hora_inicio, "Hora de início"),
        "hora_fim": _hhmm(hora_fim, "Hora de fim"),
    }


def criar_congelamento(
    *,
    nome: str,
    tipo: str,
    hora_inicio: str,
    hora_fim: str,
    data: str | None = None,
    dia_semana: int | None = None,
    ativo: bool = True,
) -> dict[str, Any]:
    dados = validar_congelamento(
        nome=nome,
        tipo=tipo,
        hora_inicio=hora_inicio,
        hora_fim=hora_fim,
        data=data,
        dia_semana=dia_semana,
    )
    item = db.criar_congelamento(**dados, ativo=ativo)
    if ativo:
        _reagendar_agendamentos_congelados()
    return item


def definir_congelamento_ativo(id_congelamento: str, ativo: bool) -> dict[str, Any] | None:
    item = db.atualizar_congelamento_ativo(id_congelamento, ativo)
    if item and ativo:
        _reagendar_agendamentos_congelados()
    return item


def apagar_congelamento(id_congelamento: str) -> bool:
    return db.apagar_congelamento(id_congelamento)


def executar_agendamento(agendamento: dict[str, Any]) -> dict[str, Any]:
    workflow = db.obter_workflow(agendamento["workflow_id"])
    if not workflow:
        raise ValueError("O fluxo deste agendamento não existe mais.")
    return executar_workflow(
        workflow,
        entrada=agendamento.get("entrada") or {},
        gatilho="agendado",
    )


def verificar_agendamentos() -> dict[str, int]:
    """Dispara agendamentos vencidos, protegendo contra dupla execução."""
    contadores = {"verificados": 0, "executados": 0, "erros": 0, "congelados": 0}
    agora_texto = db.agora()
    agora_dt = datetime.now(UTC)
    fim_congelamento = _fim_do_congelamento(agora_dt)
    devidos = db.listar_agendamentos_devidos(agora_texto)
    for agendamento in devidos:
        if fim_congelamento is not None:
            try:
                seguinte = proxima_execucao(
                    agendamento["tipo"],
                    agendamento["expressao"],
                    agora=max(fim_congelamento, agora_dt),
                )
            except ValueError as exc:
                db.registrar_resultado_agendamento(
                    agendamento["id"], sucesso=False, erro=str(exc)
                )
                contadores["erros"] += 1
                continue
            if db.pular_agendamento(
                agendamento["id"], agendamento["proxima_execucao"], seguinte
            ):
                contadores["congelados"] += 1
            continue

        try:
            proximo = proxima_execucao(agendamento["tipo"], agendamento["expressao"])
        except ValueError as exc:
            db.registrar_resultado_agendamento(
                agendamento["id"], sucesso=False, erro=str(exc)
            )
            contadores["erros"] += 1
            continue

        if not db.reservar_agendamento(
            agendamento["id"],
            agendamento["proxima_execucao"],
            proximo,
            db.agora(),
        ):
            continue
        contadores["verificados"] += 1

        try:
            execucao = executar_agendamento(agendamento)
        except Exception as exc:
            db.registrar_resultado_agendamento(
                agendamento["id"], sucesso=False, erro=str(exc)
            )
            contadores["erros"] += 1
            continue

        erro = execucao.get("erro") if execucao.get("status") == "erro" else None
        db.registrar_resultado_agendamento(
            agendamento["id"],
            sucesso=not erro,
            erro=erro,
            execucao_id=execucao.get("id"),
        )
        if erro:
            contadores["erros"] += 1
        else:
            contadores["executados"] += 1
    return contadores


def _loop() -> None:
    while not _parar.wait(INTERVALO_AGENDADOR):
        try:
            verificar_agendamentos()
        except Exception:
            logger.exception("[agendador] falha ao verificar agendamentos")
        try:
            from .gatilhos import verificar_gatilhos

            verificar_gatilhos()
        except Exception:
            logger.exception("[agendador] falha ao verificar gatilhos de dados")
        try:
            from .jornadas import retomar_vencidas

            retomar_vencidas()
        except Exception:
            logger.exception("[agendador] falha ao retomar jornadas")
        try:
            from .saas import cobrar_assinaturas

            cobrar_assinaturas()
        except Exception:
            logger.exception("[agendador] falha ao gerar cobranças")


def iniciar_agendador() -> None:
    global _parar, _thread
    if not AGENDADOR_ATIVO or (_thread and _thread.is_alive()):
        return
    _parar = threading.Event()
    _thread = threading.Thread(target=_loop, name="capivara-agendador", daemon=True)
    _thread.start()
    logger.info("[agendador] iniciado (a cada %ss, fuso %s)", INTERVALO_AGENDADOR, FUSO)


def parar_agendador() -> None:
    global _thread
    _parar.set()
    if _thread and _thread.is_alive():
        _thread.join(timeout=5)
    _thread = None
