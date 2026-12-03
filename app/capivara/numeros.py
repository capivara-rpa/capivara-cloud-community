"""Números e valores: converter, formatar, arredondar, ratear e escrever por extenso.

Funções puras (só biblioteca padrão), com ``Decimal`` onde o centavo importa::

    from core.rpa import numeros

    numeros.converter_numero("R$ 1.234,56")         # 1234.56
    numeros.formatar_numero(1234.5)                  # '1.234,50'
    numeros.formatar_percentual(0.1234)              # '12,34%'
    numeros.valor_por_extenso(1234.56)               # 'mil duzentos e trinta e quatro reais e cinquenta e seis centavos'
    numeros.ratear(100, 3)                           # [33.34, 33.33, 33.33]
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Iterable
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from .erros import ErroRPA

_LIXO = re.compile(r"[^\d,.\-+eE]")


# ---------------------------------------------------------------- conversão
def converter_numero(valor: Any, padrao: float | None = None) -> float:
    """Lê números em qualquer formato comum e devolve ``float``.

    Aceita ``"1.234,56"``, ``"1,234.56"``, ``"R$ -1.234,56"``, ``"12,5%"``,
    ``"(1.000,00)"`` (negativo contábil), ``1234`` e ``Decimal``. Se não
    conseguir e houver ``padrao``, devolve o padrão; senão levanta ``ErroRPA``.
    """
    try:
        return float(_para_decimal(valor))
    except ErroRPA:
        if padrao is not None:
            return padrao
        raise


def _para_decimal(valor: Any) -> Decimal:
    if isinstance(valor, bool):
        raise ErroRPA(f"Valor booleano não é número: {valor!r}")
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, (int, float)):
        if isinstance(valor, float) and (math.isnan(valor) or math.isinf(valor)):
            raise ErroRPA(f"Número inválido: {valor!r}")
        return Decimal(str(valor))
    texto = str(valor or "").strip()
    negativo = texto.startswith("(") and texto.endswith(")")
    texto = _LIXO.sub("", texto)
    if not texto or not any(c.isdigit() for c in texto):
        raise ErroRPA(f"Não reconheci o número '{valor}'.")
    virgula, ponto = texto.rfind(","), texto.rfind(".")
    if virgula > -1 and ponto > -1:
        decimal_sep = "," if virgula > ponto else "."
        milhar = "." if decimal_sep == "," else ","
        texto = texto.replace(milhar, "").replace(decimal_sep, ".")
    elif virgula > -1:
        partes = texto.split(",")
        texto = texto.replace(",", "") if len(partes) > 2 else texto.replace(",", ".")
    elif ponto > -1:
        partes = texto.split(".")
        # "1.234.567" ou "1.234" (3 dígitos após o ponto, padrão BR) = milhar
        if len(partes) > 2 or (len(partes[-1]) == 3 and partes[0].lstrip("-+") not in {"", "0"}):
            texto = texto.replace(".", "")
    try:
        numero = Decimal(texto)
    except InvalidOperation as exc:
        raise ErroRPA(f"Não reconheci o número '{valor}'.") from exc
    return -abs(numero) if negativo else numero


def converter_inteiro(valor: Any, padrao: int | None = None) -> int:
    """Como :func:`converter_numero`, truncando para ``int``."""
    try:
        return int(_para_decimal(valor))
    except ErroRPA:
        if padrao is not None:
            return padrao
        raise


def converter_decimal(valor: Any, casas: int | None = 2) -> Decimal:
    """``Decimal`` exato (bom para dinheiro); ``casas=None`` não arredonda."""
    numero = _para_decimal(valor)
    return arredondar_decimal(numero, casas) if casas is not None else numero


def e_numero(valor: Any) -> bool:
    """Diz se o valor pode ser lido como número."""
    try:
        _para_decimal(valor)
        return True
    except ErroRPA:
        return False


# ---------------------------------------------------------------- formatação
def formatar_numero(valor: Any, casas: int = 2, separar_milhar: bool = True) -> str:
    """``1234.5`` → ``'1.234,50'`` (padrão brasileiro)."""
    numero = arredondar_decimal(_para_decimal(valor), casas)
    texto = f"{numero:,.{casas}f}" if separar_milhar else f"{numero:.{casas}f}"
    return texto.replace(",", "§").replace(".", ",").replace("§", ".")


def formatar_moeda(valor: Any, simbolo: str = "R$", casas: int = 2) -> str:
    """``-1234.5`` → ``'-R$ 1.234,50'``."""
    numero = _para_decimal(valor)
    texto = formatar_numero(abs(numero), casas)
    return f"{'-' if numero < 0 else ''}{simbolo} {texto}".strip()


def formatar_percentual(valor: Any, casas: int = 2, ja_em_porcentagem: bool = False) -> str:
    """``0.1234`` → ``'12,34%'`` (ou ``12.34`` com ``ja_em_porcentagem=True``)."""
    numero = _para_decimal(valor)
    if not ja_em_porcentagem:
        numero *= 100
    return f"{formatar_numero(numero, casas)}%"


def formatar_bytes(tamanho: float, casas: int = 1) -> str:
    """``1536`` → ``'1,5 KB'``; ``0`` → ``'0 B'``."""
    unidades = ["B", "KB", "MB", "GB", "TB", "PB"]
    valor = float(tamanho)
    indice = 0
    while abs(valor) >= 1024 and indice < len(unidades) - 1:
        valor /= 1024
        indice += 1
    if indice == 0:
        return f"{int(valor)} B"
    return f"{formatar_numero(valor, casas, separar_milhar=False)} {unidades[indice]}"


def formatar_numero_compacto(valor: Any, casas: int = 1) -> str:
    """``1500`` → ``'1,5 mil'``; ``2300000`` → ``'2,3 mi'``; ``4e9`` → ``'4 bi'``."""
    numero = float(_para_decimal(valor))
    for limite, sufixo in ((1e12, "tri"), (1e9, "bi"), (1e6, "mi"), (1e3, "mil")):
        if abs(numero) >= limite:
            texto = formatar_numero(numero / limite, casas, separar_milhar=False)
            texto = texto.rstrip("0").rstrip(",") if "," in texto else texto
            return f"{texto} {sufixo}"
    return formatar_numero(numero, 0 if numero == int(numero) else casas)


def preencher_zeros(valor: Any, tamanho: int) -> str:
    """``42`` → ``'00042'`` (códigos, notas, matrículas)."""
    return str(valor).strip().zfill(tamanho)


# -------------------------------------------------------------- arredondar
def arredondar_decimal(valor: Any, casas: int = 2, modo: str = "comercial") -> Decimal:
    """Arredonda em ``Decimal``. ``modo``: ``comercial`` (0,5 sobe), ``bancario`` (par mais próximo) ou ``truncar``."""
    modos = {"comercial": ROUND_HALF_UP, "bancario": ROUND_HALF_EVEN, "truncar": ROUND_DOWN}
    if modo not in modos:
        raise ErroRPA("modo deve ser 'comercial', 'bancario' ou 'truncar'.")
    quantum = Decimal(1).scaleb(-casas)
    return _para_decimal(valor).quantize(quantum, rounding=modos[modo])


def arredondar(valor: Any, casas: int = 2, modo: str = "comercial") -> float:
    """Arredonda do jeito comercial (2,345 → 2,35), sem as surpresas do ``round``."""
    return float(arredondar_decimal(valor, casas, modo))


def truncar(valor: Any, casas: int = 2) -> float:
    """Corta as casas sem arredondar (2,349 → 2,34)."""
    return arredondar(valor, casas, "truncar")


def limitar(valor: Any, minimo: float | None = None, maximo: float | None = None) -> float:
    """Mantém o valor dentro de ``[minimo, maximo]``."""
    numero = converter_numero(valor)
    if minimo is not None:
        numero = max(numero, minimo)
    if maximo is not None:
        numero = min(numero, maximo)
    return numero


# --------------------------------------------------------------- cálculos
def calcular_percentual(parte: Any, total: Any, casas: int = 2) -> float:
    """Quanto ``parte`` representa de ``total``, em % (25 de 200 → 12.5)."""
    total_num = _para_decimal(total)
    if total_num == 0:
        return 0.0
    return arredondar(_para_decimal(parte) / total_num * 100, casas)


def aplicar_percentual(valor: Any, percentual: Any, casas: int = 2) -> float:
    """Soma o percentual ao valor (100 + 10% → 110; use negativo para desconto)."""
    return arredondar(_para_decimal(valor) * (1 + _para_decimal(percentual) / 100), casas)


def valor_do_percentual(valor: Any, percentual: Any, casas: int = 2) -> float:
    """Quanto é ``percentual``% de ``valor`` (10% de 250 → 25)."""
    return arredondar(_para_decimal(valor) * _para_decimal(percentual) / 100, casas)


def variacao_percentual(anterior: Any, atual: Any, casas: int = 2) -> float:
    """Variação de ``anterior`` para ``atual`` em % (100 → 120 = 20.0)."""
    base = _para_decimal(anterior)
    if base == 0:
        raise ErroRPA("Variação percentual com valor anterior zero não é definida.")
    return arredondar((_para_decimal(atual) - base) / abs(base) * 100, casas)


def ratear(total: Any, partes: int | Iterable[Any], casas: int = 2) -> list[float]:
    """Divide um valor sem perder centavos.

    ``partes`` é a quantidade (divisão igual) ou uma lista de pesos. A diferença
    de arredondamento vai para as primeiras parcelas, então a soma bate sempre.
    """
    total_dec = arredondar_decimal(total, casas)
    pesos = [Decimal(1)] * partes if isinstance(partes, int) else [_para_decimal(p) for p in partes]
    if not pesos or sum(pesos) <= 0:
        raise ErroRPA("Informe ao menos uma parte com peso positivo.")
    soma_pesos = sum(pesos)
    quantum = Decimal(1).scaleb(-casas)
    valores = [(total_dec * p / soma_pesos).quantize(quantum, rounding=ROUND_DOWN) for p in pesos]
    sobra = int((total_dec - sum(valores)) / quantum)
    passo = quantum if sobra > 0 else -quantum
    for indice in range(abs(sobra)):
        valores[indice % len(valores)] += passo
    return [float(v) for v in valores]


def juros_simples(capital: Any, taxa_percentual: Any, periodos: int, casas: int = 2) -> float:
    """Montante com juros simples: ``capital * (1 + taxa * n)``."""
    taxa = _para_decimal(taxa_percentual) / 100
    return arredondar(_para_decimal(capital) * (1 + taxa * periodos), casas)


def juros_compostos(capital: Any, taxa_percentual: Any, periodos: int, casas: int = 2) -> float:
    """Montante com juros compostos: ``capital * (1 + taxa) ** n``."""
    taxa = _para_decimal(taxa_percentual) / 100
    return arredondar(_para_decimal(capital) * (1 + taxa) ** periodos, casas)


def valor_parcela(valor: Any, taxa_percentual: Any, parcelas: int, casas: int = 2) -> float:
    """Parcela fixa (Tabela Price). Taxa zero = divisão simples."""
    if parcelas < 1:
        raise ErroRPA("parcelas deve ser 1 ou mais.")
    principal = float(_para_decimal(valor))
    taxa = float(_para_decimal(taxa_percentual)) / 100
    if taxa == 0:
        return arredondar(principal / parcelas, casas)
    return arredondar(principal * taxa / (1 - (1 + taxa) ** -parcelas), casas)


def somar(valores: Iterable[Any], casas: int | None = 2) -> float:
    """Soma valores em qualquer formato (``"1.234,56"``, ``10``, ``None`` é ignorado)."""
    total = sum((_para_decimal(v) for v in valores if v not in (None, "")), Decimal(0))
    return float(arredondar_decimal(total, casas)) if casas is not None else float(total)


def media(valores: Iterable[Any], casas: int = 2) -> float:
    numeros_ = [float(_para_decimal(v)) for v in valores if v not in (None, "")]
    if not numeros_:
        raise ErroRPA("Lista vazia: não há média.")
    return arredondar(statistics.fmean(numeros_), casas)


def mediana(valores: Iterable[Any], casas: int = 2) -> float:
    numeros_ = [float(_para_decimal(v)) for v in valores if v not in (None, "")]
    if not numeros_:
        raise ErroRPA("Lista vazia: não há mediana.")
    return arredondar(statistics.median(numeros_), casas)


def maior_e_menor(valores: Iterable[Any]) -> tuple[float, float]:
    """``(maior, menor)`` de uma lista em qualquer formato."""
    numeros_ = [float(_para_decimal(v)) for v in valores if v not in (None, "")]
    if not numeros_:
        raise ErroRPA("Lista vazia.")
    return max(numeros_), min(numeros_)


# ---------------------------------------------------------------- extenso
_UNIDADES = [
    "zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove",
    "dez", "onze", "doze", "treze", "quatorze", "quinze", "dezesseis", "dezessete",
    "dezoito", "dezenove",
]  # fmt: skip
_DEZENAS = ["", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"]
_CENTENAS = [
    "", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos",
    "seiscentos", "setecentos", "oitocentos", "novecentos",
]  # fmt: skip
_ESCALAS = [("", ""), ("mil", "mil"), ("milhão", "milhões"), ("bilhão", "bilhões"), ("trilhão", "trilhões")]


def _ate_mil(n: int) -> str:
    if n == 100:
        return "cem"
    centena, resto = divmod(n, 100)
    partes = [_CENTENAS[centena]] if centena else []
    if resto:
        if resto < 20:
            partes.append(_UNIDADES[resto])
        else:
            dezena, unidade = divmod(resto, 10)
            partes.append(_DEZENAS[dezena] + (f" e {_UNIDADES[unidade]}" if unidade else ""))
    return " e ".join(partes)


def numero_por_extenso(numero: int) -> str:
    """Inteiro por extenso: ``1234`` → ``'mil duzentos e trinta e quatro'``."""
    numero = int(numero)
    if numero < 0:
        return "menos " + numero_por_extenso(-numero)
    if numero == 0:
        return "zero"
    if numero >= 10**15:
        raise ErroRPA("Número grande demais para escrever por extenso.")
    grupos: list[int] = []
    while numero:
        numero, grupo = divmod(numero, 1000)
        grupos.append(grupo)
    partes: list[tuple[int, str]] = []
    for indice in range(len(grupos) - 1, -1, -1):
        grupo = grupos[indice]
        if not grupo:
            continue
        singular, plural = _ESCALAS[indice]
        if indice == 1:
            texto = "mil" if grupo == 1 else f"{_ate_mil(grupo)} mil"
        elif indice > 1:
            texto = f"{_ate_mil(grupo)} {singular if grupo == 1 else plural}"
        else:
            texto = _ate_mil(grupo)
        partes.append((grupo, texto))
    resultado = partes[0][1]
    for grupo, texto in partes[1:]:
        # "e" quando o grupo seguinte é < 100 ou centena exata ("mil e cem", "mil e vinte")
        conector = " e " if grupo < 100 or grupo % 100 == 0 else " "
        resultado += conector + texto
    return resultado


def valor_por_extenso(valor: Any, moeda: tuple[str, str] = ("real", "reais"), centavos: tuple[str, str] = ("centavo", "centavos")) -> str:
    """``1234.56`` → ``'mil duzentos e trinta e quatro reais e cinquenta e seis centavos'``.

    Usa "de reais" para milhões redondos (``1000000`` → ``'um milhão de reais'``).
    """
    numero = arredondar_decimal(valor, 2)
    negativo = numero < 0
    numero = abs(numero)
    inteiro = int(numero)
    cents = int((numero - inteiro) * 100)
    partes: list[str] = []
    if inteiro:
        texto = numero_por_extenso(inteiro)
        de = " de" if inteiro >= 1_000_000 and inteiro % 1_000_000 == 0 else ""
        partes.append(f"{texto}{de} {moeda[0] if inteiro == 1 else moeda[1]}")
    if cents:
        partes.append(f"{numero_por_extenso(cents)} {centavos[0] if cents == 1 else centavos[1]}")
    if not partes:
        return f"zero {moeda[1]}"
    texto = " e ".join(partes)
    return ("menos " if negativo else "") + texto
