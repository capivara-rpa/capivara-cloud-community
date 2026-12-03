"""Datas e horas do jeito brasileiro: somar, comparar, formatar e dias úteis.

Funções puras (só biblioteca padrão) que aceitam ``date``, ``datetime`` ou texto
(``"31/12/2026"``, ``"2026-12-31"``, ``"31-12-2026 14:30"``...)::

    from core.rpa import datas

    datas.adicionar_meses("31/01/2026", 1)      # date(2026, 2, 28)
    datas.ultimo_dia_util_do_mes(2026, 12)      # date(2026, 12, 31)
    datas.data_por_extenso("2026-12-03")        # '3 de dezembro de 2026'
    datas.competencia("2026-12-03")             # '12/2026'
    datas.duracao_legivel(3723)                 # '1h 02min 03s'

Feriados: nacionais (fixos + Carnaval, Sexta-feira Santa e Corpus Christi).
Feriados locais podem ser passados em ``feriados_extras``.
"""

from __future__ import annotations

import calendar
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from .erros import ErroRPA, logger

DIAS_SEMANA = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]  # fmt: skip

_FORMATOS = (
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
    "%d/%m/%y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%Y%m%d",
    "%d%m%Y",
)


# ---------------------------------------------------------------- conversão
def para_datetime(valor: str | date | datetime | int | float, formato: str | None = None) -> datetime:
    """Converte texto, ``date``, ``datetime`` ou timestamp em ``datetime``.

    Sem ``formato``, tenta os formatos brasileiros e ISO mais comuns.
    """
    if isinstance(valor, datetime):
        return valor
    if isinstance(valor, date):
        return datetime(valor.year, valor.month, valor.day)
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return datetime.fromtimestamp(valor)
    texto = str(valor or "").strip()
    if not texto:
        raise ErroRPA("Data vazia.")
    if formato:
        try:
            return datetime.strptime(texto, formato)
        except ValueError as exc:
            raise ErroRPA(f"Data '{texto}' não está no formato {formato}.") from exc
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        pass
    for candidato in _FORMATOS:
        try:
            return datetime.strptime(texto, candidato)
        except ValueError:
            continue
    raise ErroRPA(f"Não reconheci a data '{texto}'. Informe o formato (ex.: '%d/%m/%Y').")


def para_data(valor: str | date | datetime | int | float, formato: str | None = None) -> date:
    """Como :func:`para_datetime`, devolvendo só a data."""
    return para_datetime(valor, formato).date()


def hoje() -> date:
    """Data de hoje."""
    return date.today()


def agora() -> datetime:
    """Data e hora atuais (sem microssegundos)."""
    return datetime.now().replace(microsecond=0)


def formatar_data(valor: str | date | datetime, formato: str = "%d/%m/%Y") -> str:
    """Formata uma data (padrão ``dd/mm/aaaa``)."""
    return para_datetime(valor).strftime(formato)


def formatar_data_hora(valor: str | date | datetime | None = None, formato: str = "%d/%m/%Y %H:%M:%S") -> str:
    """Data e hora formatadas (padrão: agora, ``dd/mm/aaaa hh:mm:ss``)."""
    return para_datetime(valor if valor is not None else agora()).strftime(formato)


def data_iso(valor: str | date | datetime) -> str:
    """Data no formato ISO ``aaaa-mm-dd`` (útil para APIs)."""
    return para_data(valor).isoformat()


def timestamp(valor: str | date | datetime | None = None) -> int:
    """Timestamp Unix (segundos) de uma data — ou de agora."""
    return int(para_datetime(valor if valor is not None else agora()).timestamp())


def carimbo_arquivo(valor: datetime | None = None) -> str:
    """Carimbo para nomes de arquivo: ``20261203_143005``."""
    return (valor or agora()).strftime("%Y%m%d_%H%M%S")


# ------------------------------------------------------------------- somar
def adicionar_dias(valor: str | date | datetime, dias: int) -> date:
    """Soma (ou subtrai, com negativo) dias corridos."""
    return para_data(valor) + timedelta(days=dias)


def adicionar_semanas(valor: str | date | datetime, semanas: int) -> date:
    return para_data(valor) + timedelta(weeks=semanas)


def adicionar_meses(valor: str | date | datetime, meses: int) -> date:
    """Soma meses ajustando o fim do mês (31/01 + 1 mês = 28/02 ou 29/02)."""
    base = para_data(valor)
    total = base.year * 12 + (base.month - 1) + meses
    ano, mes = divmod(total, 12)
    mes += 1
    dia = min(base.day, calendar.monthrange(ano, mes)[1])
    return date(ano, mes, dia)


def adicionar_anos(valor: str | date | datetime, anos: int) -> date:
    """Soma anos (29/02 vira 28/02 em ano não bissexto)."""
    return adicionar_meses(valor, anos * 12)


def adicionar_horas(valor: str | date | datetime, horas: float) -> datetime:
    return para_datetime(valor) + timedelta(hours=horas)


def adicionar_minutos(valor: str | date | datetime, minutos: float) -> datetime:
    return para_datetime(valor) + timedelta(minutes=minutos)


# ---------------------------------------------------------------- comparar
def diferenca_em_dias(inicio: str | date | datetime, fim: str | date | datetime) -> int:
    """Dias corridos de ``inicio`` até ``fim`` (negativo se ``fim`` for antes)."""
    return (para_data(fim) - para_data(inicio)).days


def diferenca_em_horas(inicio: str | date | datetime, fim: str | date | datetime) -> float:
    return round((para_datetime(fim) - para_datetime(inicio)).total_seconds() / 3600, 4)


def diferenca_em_minutos(inicio: str | date | datetime, fim: str | date | datetime) -> float:
    return round((para_datetime(fim) - para_datetime(inicio)).total_seconds() / 60, 2)


def diferenca_em_meses(inicio: str | date | datetime, fim: str | date | datetime) -> int:
    """Meses completos entre duas datas."""
    a, b = para_data(inicio), para_data(fim)
    sinal = 1
    if b < a:
        a, b, sinal = b, a, -1
    meses = (b.year - a.year) * 12 + (b.month - a.month)
    if b.day < a.day and b != date(b.year, b.month, calendar.monthrange(b.year, b.month)[1]):
        meses -= 1
    return meses * sinal


def esta_entre(valor: str | date | datetime, inicio: str | date | datetime, fim: str | date | datetime) -> bool:
    """Diz se a data está no intervalo (inclusive)."""
    return para_data(inicio) <= para_data(valor) <= para_data(fim)


def venceu(valor: str | date | datetime, referencia: str | date | datetime | None = None) -> bool:
    """Diz se a data já passou (em relação a hoje ou à ``referencia``)."""
    return para_data(valor) < (para_data(referencia) if referencia is not None else hoje())


def dias_para_vencer(valor: str | date | datetime, referencia: str | date | datetime | None = None) -> int:
    """Dias que faltam até a data (negativo se já venceu)."""
    return diferenca_em_dias(referencia if referencia is not None else hoje(), valor)


# -------------------------------------------------------------- calendário
def primeiro_dia_do_mes(valor: str | date | datetime | None = None) -> date:
    base = para_data(valor) if valor is not None else hoje()
    return base.replace(day=1)


def ultimo_dia_do_mes(valor: str | date | datetime | None = None) -> date:
    base = para_data(valor) if valor is not None else hoje()
    return base.replace(day=calendar.monthrange(base.year, base.month)[1])


def primeiro_dia_do_ano(valor: str | date | datetime | None = None) -> date:
    base = para_data(valor) if valor is not None else hoje()
    return date(base.year, 1, 1)


def ultimo_dia_do_ano(valor: str | date | datetime | None = None) -> date:
    base = para_data(valor) if valor is not None else hoje()
    return date(base.year, 12, 31)


def inicio_da_semana(valor: str | date | datetime | None = None) -> date:
    """Segunda-feira da semana da data."""
    base = para_data(valor) if valor is not None else hoje()
    return base - timedelta(days=base.weekday())


def fim_da_semana(valor: str | date | datetime | None = None) -> date:
    """Domingo da semana da data."""
    return inicio_da_semana(valor) + timedelta(days=6)


def dias_no_mes(ano: int, mes: int) -> int:
    return calendar.monthrange(ano, mes)[1]


def e_bissexto(ano: int) -> bool:
    return calendar.isleap(ano)


def nome_dia_semana(valor: str | date | datetime | None = None) -> str:
    """Nome do dia da semana em português (``'quinta-feira'``)."""
    base = para_data(valor) if valor is not None else hoje()
    return DIAS_SEMANA[base.weekday()]


def nome_mes(mes_ou_data: int | str | date | datetime | None = None) -> str:
    """Nome do mês em português (aceita número 1–12 ou data)."""
    if isinstance(mes_ou_data, int) and not isinstance(mes_ou_data, bool):
        if not 1 <= mes_ou_data <= 12:
            raise ErroRPA(f"Mês inválido: {mes_ou_data}")
        return MESES[mes_ou_data - 1]
    base = para_data(mes_ou_data) if mes_ou_data is not None else hoje()
    return MESES[base.month - 1]


def data_por_extenso(valor: str | date | datetime | None = None, com_dia_semana: bool = False) -> str:
    """``'3 de dezembro de 2026'`` (ou ``'quinta-feira, 3 de dezembro de 2026'``)."""
    base = para_data(valor) if valor is not None else hoje()
    texto = f"{base.day} de {MESES[base.month - 1]} de {base.year}"
    return f"{DIAS_SEMANA[base.weekday()]}, {texto}" if com_dia_semana else texto


def competencia(valor: str | date | datetime | None = None, formato: str = "%m/%Y") -> str:
    """Competência (mês/ano) da data: ``'12/2026'``."""
    base = para_data(valor) if valor is not None else hoje()
    return base.strftime(formato)


def competencia_anterior(valor: str | date | datetime | None = None, formato: str = "%m/%Y") -> str:
    """Competência do mês anterior: em 03/01/2027 devolve ``'12/2026'``."""
    base = primeiro_dia_do_mes(valor)
    return (base - timedelta(days=1)).strftime(formato)


def trimestre(valor: str | date | datetime | None = None) -> int:
    base = para_data(valor) if valor is not None else hoje()
    return (base.month - 1) // 3 + 1


def semana_do_ano(valor: str | date | datetime | None = None) -> int:
    """Número da semana ISO (1–53)."""
    base = para_data(valor) if valor is not None else hoje()
    return base.isocalendar()[1]


def intervalo_de_datas(inicio: str | date | datetime, fim: str | date | datetime, passo_dias: int = 1) -> list[date]:
    """Lista de datas de ``inicio`` a ``fim`` (inclusive)."""
    if passo_dias == 0:
        raise ErroRPA("passo_dias não pode ser zero.")
    atual, final = para_data(inicio), para_data(fim)
    dias: list[date] = []
    while (atual <= final) if passo_dias > 0 else (atual >= final):
        dias.append(atual)
        atual += timedelta(days=passo_dias)
    return dias


# -------------------------------------------------------- dias úteis/feriados
def feriados_do_ano(ano: int, feriados_extras: Iterable[str | date] | None = None) -> list[date]:
    """Feriados nacionais do ano (mais ``feriados_extras``), em ordem."""
    from .feriados import feriados as _feriados

    dias = set(_feriados(ano))
    for extra in feriados_extras or []:
        dia = para_data(extra)
        if dia.year == ano:
            dias.add(dia)
    return sorted(dias)


def _conjunto_feriados(anos: Iterable[int], extras: Iterable[str | date] | None) -> set[date]:
    extras_datas = {para_data(e) for e in extras or []}
    dias: set[date] = set(extras_datas)
    for ano in set(anos):
        dias.update(feriados_do_ano(ano))
    return dias


def e_fim_de_semana(valor: str | date | datetime | None = None) -> bool:
    base = para_data(valor) if valor is not None else hoje()
    return base.weekday() >= 5


def e_feriado(valor: str | date | datetime | None = None, feriados_extras: Iterable[str | date] | None = None) -> bool:
    """Diz se a data é feriado nacional (ou está em ``feriados_extras``)."""
    base = para_data(valor) if valor is not None else hoje()
    return base in _conjunto_feriados([base.year], feriados_extras)


def e_dia_util(valor: str | date | datetime | None = None, feriados_extras: Iterable[str | date] | None = None) -> bool:
    """Dia útil = não é fim de semana nem feriado."""
    base = para_data(valor) if valor is not None else hoje()
    return not e_fim_de_semana(base) and not e_feriado(base, feriados_extras)


def somar_dias_uteis(
    valor: str | date | datetime, dias: int, feriados_extras: Iterable[str | date] | None = None
) -> date:
    """Soma (ou subtrai) dias úteis pulando fins de semana e feriados nacionais."""
    atual = para_data(valor)
    passo = 1 if dias >= 0 else -1
    restantes = abs(dias)
    while restantes:
        atual += timedelta(days=passo)
        if e_dia_util(atual, feriados_extras):
            restantes -= 1
    return atual


def contar_dias_uteis(
    inicio: str | date | datetime,
    fim: str | date | datetime,
    feriados_extras: Iterable[str | date] | None = None,
) -> int:
    """Dias úteis entre duas datas (inclusive), com feriados nacionais."""
    a, b = sorted((para_data(inicio), para_data(fim)))
    return sum(1 for dia in intervalo_de_datas(a, b) if e_dia_util(dia, feriados_extras))


def proximo_dia_util(
    valor: str | date | datetime | None = None,
    incluir_hoje: bool = False,
    feriados_extras: Iterable[str | date] | None = None,
) -> date:
    """Próximo dia útil (a própria data se ``incluir_hoje`` e ela for útil)."""
    base = para_data(valor) if valor is not None else hoje()
    if incluir_hoje and e_dia_util(base, feriados_extras):
        return base
    return somar_dias_uteis(base, 1, feriados_extras)


def dia_util_anterior(
    valor: str | date | datetime | None = None, feriados_extras: Iterable[str | date] | None = None
) -> date:
    base = para_data(valor) if valor is not None else hoje()
    return somar_dias_uteis(base, -1, feriados_extras)


def primeiro_dia_util_do_mes(
    ano: int | None = None, mes: int | None = None, feriados_extras: Iterable[str | date] | None = None
) -> date:
    base = hoje()
    dia = date(ano or base.year, mes or base.month, 1)
    return proximo_dia_util(dia, incluir_hoje=True, feriados_extras=feriados_extras)


def ultimo_dia_util_do_mes(
    ano: int | None = None, mes: int | None = None, feriados_extras: Iterable[str | date] | None = None
) -> date:
    base = hoje()
    dia = ultimo_dia_do_mes(date(ano or base.year, mes or base.month, 1))
    while not e_dia_util(dia, feriados_extras):
        dia -= timedelta(days=1)
    return dia


def enesimo_dia_util_do_mes(
    n: int, ano: int | None = None, mes: int | None = None, feriados_extras: Iterable[str | date] | None = None
) -> date:
    """N-ésimo dia útil do mês (ex.: 5º dia útil para pagamento de salário)."""
    if n < 1:
        raise ErroRPA("n deve ser 1 ou mais.")
    primeiro = primeiro_dia_util_do_mes(ano, mes, feriados_extras)
    return somar_dias_uteis(primeiro, n - 1, feriados_extras)


# ----------------------------------------------------------------- duração
def duracao_legivel(segundos: float) -> str:
    """``3723`` → ``'1h 02min 03s'``; ``95`` → ``'1min 35s'``; ``0.4`` → ``'0s'``."""
    total = int(round(abs(segundos)))
    dias, resto = divmod(total, 86400)
    horas, resto = divmod(resto, 3600)
    minutos, segs = divmod(resto, 60)
    partes = []
    if dias:
        partes.append(f"{dias}d")
    if horas or dias:
        partes.append(f"{horas}h")
    if minutos or horas or dias:
        partes.append(f"{minutos:02d}min" if partes else f"{minutos}min")
    partes.append(f"{segs:02d}s" if partes else f"{segs}s")
    return ("-" if segundos < 0 else "") + " ".join(partes)


@contextmanager
def cronometro(descricao: str = "etapa") -> Iterator[dict[str, float]]:
    """Mede o tempo de um bloco e registra no log.

    ::

        with datas.cronometro("baixar relatórios") as tempo:
            ...
        print(tempo["segundos"])
    """
    resultado: dict[str, float] = {"segundos": 0.0}
    inicio = time.perf_counter()
    try:
        yield resultado
    finally:
        resultado["segundos"] = round(time.perf_counter() - inicio, 3)
        logger.info(f"⏱ {descricao}: {duracao_legivel(resultado['segundos'])}")
