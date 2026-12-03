"""Validações e formatos brasileiros (CPF, CNPJ, CEP, telefone, datas, moeda).

Tudo em português e sem dependência externa::

    from core.rpa import validacao

    validacao.validar_cpf("529.982.247-25")       # True
    validacao.formatar_cnpj("11222333000181")     # '11.222.333/0001-81'
    validacao.adicionar_dias_uteis("2026-01-02", 5)
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from .erros import ErroRPA, logger

_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_FORMATOS_DATA = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%y")


def limpar_digitos(valor: str | int) -> str:
    """Remove tudo que não for dígito."""
    return re.sub(r"\D", "", str(valor))


# ----------------------------------------------------------------------
# CPF / CNPJ
# ----------------------------------------------------------------------
def _digito_cpf(digitos: str, posicao: int) -> int:
    soma = sum(int(digitos[indice]) * (posicao + 1 - indice) for indice in range(posicao))
    return (soma * 10 % 11) % 10


def validar_cpf(cpf: str | int) -> bool:
    """Valida um CPF (com ou sem pontuação)."""
    digitos = limpar_digitos(cpf)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    valido = all(_digito_cpf(digitos, posicao) == int(digitos[posicao]) for posicao in (9, 10))
    logger.debug(f"CPF válido? {valido}")
    return valido


def formatar_cpf(cpf: str | int) -> str:
    """Formata um CPF como ``000.000.000-00``."""
    digitos = limpar_digitos(cpf)
    if len(digitos) != 11:
        raise ErroRPA(f"CPF precisa ter 11 dígitos: {cpf!r}")
    return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"


def gerar_cpf(formatar: bool = True) -> str:
    """Gera um CPF válido (útil para testes e massa de dados)."""
    import secrets

    while True:
        base = "".join(str(secrets.randbelow(10)) for _ in range(9))
        if len(set(base)) == 1:
            continue
        primeiro = _digito_cpf(base, 9)
        segundo = _digito_cpf(base + str(primeiro), 10)
        cpf = base + str(primeiro) + str(segundo)
        if validar_cpf(cpf):
            return formatar_cpf(cpf) if formatar else cpf


def _digito_cnpj(digitos: str, pesos: list[int]) -> int:
    soma = sum(int(digito) * peso for digito, peso in zip(digitos, pesos, strict=True))
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def validar_cnpj(cnpj: str | int) -> bool:
    """Valida um CNPJ (com ou sem pontuação)."""
    digitos = limpar_digitos(cnpj)
    if len(digitos) != 14 or len(set(digitos)) == 1:
        return False
    pesos_1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos_2 = [6, *pesos_1]
    primeiro = _digito_cnpj(digitos[:12], pesos_1)
    segundo = _digito_cnpj(digitos[:12] + str(primeiro), pesos_2)
    valido = digitos[-2:] == f"{primeiro}{segundo}"
    logger.debug(f"CNPJ válido? {valido}")
    return valido


def formatar_cnpj(cnpj: str | int) -> str:
    """Formata um CNPJ como ``00.000.000/0000-00``."""
    digitos = limpar_digitos(cnpj)
    if len(digitos) != 14:
        raise ErroRPA(f"CNPJ precisa ter 14 dígitos: {cnpj!r}")
    return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"


def gerar_cnpj(formatar: bool = True) -> str:
    """Gera um CNPJ válido (útil para testes e massa de dados)."""
    import secrets

    while True:
        base = "".join(str(secrets.randbelow(10)) for _ in range(8)) + "0001"
        if len(set(base)) == 1:
            continue
        pesos_1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        pesos_2 = [6, *pesos_1]
        primeiro = _digito_cnpj(base, pesos_1)
        segundo = _digito_cnpj(base + str(primeiro), pesos_2)
        cnpj = base + str(primeiro) + str(segundo)
        if validar_cnpj(cnpj):
            return formatar_cnpj(cnpj) if formatar else cnpj


def validar_cpf_ou_cnpj(documento: str | int) -> bool:
    """Valida automaticamente como CPF (11 dígitos) ou CNPJ (14 dígitos)."""
    digitos = limpar_digitos(documento)
    if len(digitos) == 11:
        return validar_cpf(digitos)
    if len(digitos) == 14:
        return validar_cnpj(digitos)
    return False


def formatar_documento(documento: str | int) -> str:
    """Formata como CPF ou CNPJ conforme a quantidade de dígitos."""
    digitos = limpar_digitos(documento)
    if len(digitos) == 11:
        return formatar_cpf(digitos)
    if len(digitos) == 14:
        return formatar_cnpj(digitos)
    raise ErroRPA(f"Documento precisa ter 11 (CPF) ou 14 (CNPJ) dígitos: {documento!r}")


# ----------------------------------------------------------------------
# CEP / telefone / e-mail
# ----------------------------------------------------------------------
def validar_cep(cep: str | int) -> bool:
    """Valida um CEP brasileiro (8 dígitos, diferente de 00000000)."""
    digitos = limpar_digitos(cep)
    valido = len(digitos) == 8 and digitos != "00000000"
    logger.debug(f"CEP válido? {valido}")
    return valido


def formatar_cep(cep: str | int) -> str:
    """Formata um CEP como ``00000-000``."""
    digitos = limpar_digitos(cep)
    if len(digitos) != 8:
        raise ErroRPA(f"CEP precisa ter 8 dígitos: {cep!r}")
    return f"{digitos[:5]}-{digitos[5:]}"


def validar_telefone_br(telefone: str | int) -> bool:
    """Valida telefone brasileiro com DDD (fixo com 10 ou celular com 11 dígitos)."""
    digitos = limpar_digitos(telefone)
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    if len(digitos) not in (10, 11):
        return False
    ddd = int(digitos[:2])
    if not 11 <= ddd <= 99:
        return False
    numero = digitos[2:]
    if len(numero) == 9:
        return numero.startswith("9")
    return numero[0] in "2345"


def formatar_telefone_br(telefone: str | int) -> str:
    """Formata telefone como ``(11) 98765-4321`` ou ``(11) 3456-7890``."""
    if not validar_telefone_br(telefone):
        raise ErroRPA(f"Telefone brasileiro inválido: {telefone!r}")
    digitos = limpar_digitos(telefone)
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    ddd, numero = digitos[:2], digitos[2:]
    if len(numero) == 9:
        return f"({ddd}) {numero[:5]}-{numero[5:]}"
    return f"({ddd}) {numero[:4]}-{numero[4:]}"


def validar_email(email: str) -> bool:
    """Valida o formato de um e-mail."""
    valido = bool(_EMAIL.match(str(email).strip()))
    logger.debug(f"E-mail válido? {valido}")
    return valido


# ----------------------------------------------------------------------
# Datas
# ----------------------------------------------------------------------
def _para_data(valor: str | date | datetime) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    for formato in _FORMATOS_DATA:
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    raise ErroRPA(f"Data inválida: {valor!r}. Use, por exemplo, '31/12/2026'.")


def validar_data(data: str | date | datetime, formato: str = "%d/%m/%Y") -> bool:
    """Diz se o texto representa uma data válida no formato informado."""
    if isinstance(data, (date, datetime)):
        return True
    try:
        datetime.strptime(str(data).strip(), formato)
        return True
    except ValueError:
        return False


def converter_data(
    data: str | date | datetime,
    de: str = "%d/%m/%Y",
    para: str = "%Y-%m-%d",
) -> str:
    """Converte uma data entre formatos (ou de ``date`` para texto)."""
    if isinstance(data, datetime):
        return data.strftime(para)
    if isinstance(data, date):
        return data.strftime(para)
    try:
        convertida = datetime.strptime(str(data).strip(), de)
    except ValueError as erro:
        raise ErroRPA(f"Data {data!r} não está no formato {de!r}.") from erro
    return convertida.strftime(para)


def formatar_data_br(data: str | date | datetime) -> str:
    """Formata qualquer data aceita para ``dd/mm/aaaa``."""
    return _para_data(data).strftime("%d/%m/%Y")


def _e_dia_util(dia: date, feriados: set[date] | None) -> bool:
    return dia.weekday() < 5 and (feriados is None or dia not in feriados)


def adicionar_dias_uteis(
    data: str | date | datetime,
    dias: int,
    feriados: set[date] | None = None,
) -> date:
    """Soma (ou subtrai) dias úteis, pulando fins de semana e feriados."""
    atual = _para_data(data)
    if dias == 0:
        return atual
    passo = 1 if dias > 0 else -1
    restantes = abs(dias)
    while restantes:
        atual += timedelta(days=passo)
        if _e_dia_util(atual, feriados):
            restantes -= 1
    return atual


def dias_uteis_entre(
    inicio: str | date | datetime,
    fim: str | date | datetime,
    feriados: set[date] | None = None,
) -> int:
    """Conta dias úteis entre duas datas (início incluso, fim excluso)."""
    inicio_data, fim_data = _para_data(inicio), _para_data(fim)
    if inicio_data > fim_data:
        return -dias_uteis_entre(fim_data, inicio_data, feriados)
    total = 0
    atual = inicio_data
    while atual < fim_data:
        if _e_dia_util(atual, feriados):
            total += 1
        atual += timedelta(days=1)
    return total


def proximo_dia_util(
    data: str | date | datetime,
    feriados: set[date] | None = None,
) -> date:
    """Retorna o próximo dia útil depois da data informada."""
    atual = _para_data(data) + timedelta(days=1)
    while not _e_dia_util(atual, feriados):
        atual += timedelta(days=1)
    return atual


def idade(data_nascimento: str | date | datetime, referencia: str | date | datetime | None = None) -> int:
    """Calcula a idade em anos completos."""
    nascimento = _para_data(data_nascimento)
    hoje = _para_data(referencia) if referencia else date.today()
    if nascimento > hoje:
        raise ErroRPA("A data de nascimento não pode ser futura.")
    return hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))


# ----------------------------------------------------------------------
# Moeda
# ----------------------------------------------------------------------
def formatar_moeda_br(valor: float | int) -> str:
    """Formata um número como moeda brasileira: ``R$ 1.234,56``."""
    try:
        numero = float(valor)
    except (TypeError, ValueError) as erro:
        raise ErroRPA(f"Valor monetário inválido: {valor!r}") from erro
    sinal = "-" if numero < 0 else ""
    texto = f"{abs(numero):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


def converter_moeda_br(texto: str | float | int) -> float:
    """Converte ``'R$ 1.234,56'`` para ``1234.56``."""
    if isinstance(texto, (int, float)):
        return float(texto)
    limpo = str(texto).replace("R$", "").replace(" ", "").strip()
    negativo = (limpo.startswith("(") and limpo.endswith(")")) or limpo.startswith("-")
    limpo = limpo.strip("()-")
    if not limpo:
        raise ErroRPA(f"Valor monetário inválido: {texto!r}")
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    try:
        numero = float(limpo)
    except ValueError as erro:
        raise ErroRPA(f"Valor monetário inválido: {texto!r}") from erro
    return -numero if negativo else numero


# ----------------------------------------------------------------------
# Outros documentos e códigos brasileiros
# ----------------------------------------------------------------------
_UFS_IBGE = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
    "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
    "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}  # fmt: skip
_PLACA_ANTIGA = re.compile(r"^[A-Z]{3}\d{4}$")
_PLACA_MERCOSUL = re.compile(r"^[A-Z]{3}\d[A-Z]\d{2}$")


def _mod11(digitos: str, pesos: list[int]) -> int:
    soma = sum(int(d) * p for d, p in zip(digitos, pesos, strict=False))
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def validar_pis(pis: str | int) -> bool:
    """Valida PIS/PASEP/NIT (11 dígitos)."""
    digitos = limpar_digitos(pis)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    return _mod11(digitos[:10], [3, 2, 9, 8, 7, 6, 5, 4, 3, 2]) == int(digitos[10])


def formatar_pis(pis: str | int) -> str:
    """``12345678919`` → ``'123.45678.91-9'``."""
    d = limpar_digitos(pis).zfill(11)
    return f"{d[:3]}.{d[3:8]}.{d[8:10]}-{d[10]}"


def validar_placa(placa: str) -> bool:
    """Placa antiga (``ABC1234``) ou Mercosul (``ABC1D23``), com ou sem hífen."""
    texto = re.sub(r"[\s-]", "", str(placa)).upper()
    return bool(_PLACA_ANTIGA.match(texto) or _PLACA_MERCOSUL.match(texto))


def formatar_placa(placa: str) -> str:
    """``abc1234`` → ``'ABC-1234'``; Mercosul fica sem hífen (``'ABC1D23'``)."""
    texto = re.sub(r"[\s-]", "", str(placa)).upper()
    if _PLACA_ANTIGA.match(texto):
        return f"{texto[:3]}-{texto[3:]}"
    if _PLACA_MERCOSUL.match(texto):
        return texto
    raise ErroRPA(f"Placa inválida: {placa}")


def placa_para_mercosul(placa: str) -> str:
    """Converte a placa antiga para o padrão Mercosul (2º dígito vira letra: 0→A … 9→J)."""
    texto = re.sub(r"[\s-]", "", str(placa)).upper()
    if _PLACA_MERCOSUL.match(texto):
        return texto
    if not _PLACA_ANTIGA.match(texto):
        raise ErroRPA(f"Placa inválida: {placa}")
    return texto[:4] + "ABCDEFGHIJ"[int(texto[4])] + texto[5:]


def validar_renavam(renavam: str | int) -> bool:
    """Valida o RENAVAM (11 dígitos; os antigos de 9 recebem zeros à esquerda)."""
    digitos = limpar_digitos(renavam).zfill(11)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    soma = sum(int(d) * p for d, p in zip(digitos[:10][::-1], [2, 3, 4, 5, 6, 7, 8, 9, 2, 3], strict=False))
    digito = (soma * 10) % 11
    return (0 if digito == 10 else digito) == int(digitos[10])


def validar_cartao_credito(numero: str | int) -> bool:
    """Valida o número do cartão pelo algoritmo de Luhn (13 a 19 dígitos)."""
    digitos = limpar_digitos(numero)
    if not 13 <= len(digitos) <= 19:
        return False
    total = 0
    for indice, caractere in enumerate(reversed(digitos)):
        valor = int(caractere)
        if indice % 2:
            valor *= 2
            if valor > 9:
                valor -= 9
        total += valor
    return total % 10 == 0


def bandeira_cartao(numero: str | int) -> str | None:
    """Bandeira provável pelo prefixo (``visa``, ``mastercard``, ``amex``, ``elo``, ``hipercard``, ``diners``)."""
    d = limpar_digitos(numero)
    prefixos = [
        ("elo", r"^(4011(78|79)|43(1274|8935)|45(1416|7393|763(1|2))|50(4175|6699|67[0-7]\d|9\d{3})|627780|63(6297|6368)|65(0(0(3([1-3]|[5-9])|4\d|5[0-1])|4(0[5-9]|[1-3]\d|8[5-9]|9\d)|5([0-2]\d|3[0-8]|4[1-9]|[5-8]\d|9[0-8])|7(0\d|1[0-8]|2[0-7])|9(0[1-9]|[1-6]\d|7[0-8]))|16(5[2-9]|[6-7]\d)|50(0\d|1\d|2[1-9]|[3-4]\d|5[0-8])))"),
        ("hipercard", r"^(606282|3841)"),
        ("amex", r"^3[47]"),
        ("diners", r"^3(0[0-5]|[68])"),
        ("visa", r"^4"),
        ("mastercard", r"^(5[1-5]|2(2[2-9]|[3-6]\d|7[01]|720))"),
    ]
    for nome, padrao in prefixos:
        if re.match(padrao, d):
            return nome
    return None


def validar_chave_nfe(chave: str) -> bool:
    """Valida a chave de acesso de NF-e/NFC-e/CT-e (44 dígitos, DV módulo 11)."""
    digitos = limpar_digitos(chave)
    if len(digitos) != 44:
        return False
    pesos = [(2 + i % 8) for i in range(43)][::-1]
    soma = sum(int(d) * p for d, p in zip(digitos[:43], pesos, strict=False))
    resto = soma % 11
    dv = 0 if resto < 2 else 11 - resto
    return dv == int(digitos[43])


def dados_chave_nfe(chave: str) -> dict[str, str]:
    """Decompõe a chave de acesso: UF, ano/mês de emissão, CNPJ do emitente, modelo, série e número."""
    digitos = limpar_digitos(chave)
    if not validar_chave_nfe(digitos):
        raise ErroRPA("Chave de acesso inválida.")
    modelos = {"55": "NF-e", "65": "NFC-e", "57": "CT-e", "58": "MDF-e", "67": "CT-e OS"}
    return {
        "uf_codigo": digitos[:2],
        "uf": _UFS_IBGE.get(digitos[:2], ""),
        "ano_mes": f"20{digitos[2:4]}-{digitos[4:6]}",
        "cnpj_emitente": digitos[6:20],
        "modelo": digitos[20:22],
        "modelo_nome": modelos.get(digitos[20:22], ""),
        "serie": str(int(digitos[22:25])),
        "numero": str(int(digitos[25:34])),
        "tipo_emissao": digitos[34],
        "codigo_numerico": digitos[35:43],
        "digito": digitos[43],
    }


def formatar_chave_nfe(chave: str) -> str:
    """Chave de acesso em blocos de 4 dígitos (como no DANFE)."""
    digitos = limpar_digitos(chave)
    return " ".join(digitos[i : i + 4] for i in range(0, len(digitos), 4))


def _mod10_boleto(numero: str) -> int:
    total = 0
    for indice, caractere in enumerate(reversed(numero)):
        valor = int(caractere) * (2 if indice % 2 == 0 else 1)
        total += valor // 10 + valor % 10
    return (10 - total % 10) % 10


def _mod11_boleto(numero: str) -> int:
    total = sum(int(c) * (2 + i % 8) for i, c in enumerate(reversed(numero)))
    dv = 11 - total % 11
    return 1 if dv in (0, 10, 11) else dv


def _codigo_barras_boleto(linha: str) -> str:
    d = limpar_digitos(linha)
    if len(d) == 44:
        return d
    if len(d) != 47:
        raise ErroRPA("Boleto bancário: informe a linha digitável (47 dígitos) ou o código de barras (44).")
    return d[:4] + d[32] + d[33:47] + d[4:9] + d[10:20] + d[21:31]


def validar_boleto(linha_ou_codigo: str) -> bool:
    """Valida boleto bancário (linha digitável de 47 dígitos ou código de barras de 44)."""
    d = limpar_digitos(linha_ou_codigo)
    try:
        if len(d) == 47:
            campos = ((d[:9], d[9]), (d[10:20], d[20]), (d[21:31], d[31]))
            if any(_mod10_boleto(c) != int(dv) for c, dv in campos):
                return False
        codigo = _codigo_barras_boleto(d)
    except ErroRPA:
        return False
    return _mod11_boleto(codigo[:4] + codigo[5:]) == int(codigo[4])


def dados_boleto(linha_ou_codigo: str, referencia: date | None = None) -> dict[str, object]:
    """Banco, valor e vencimento de um boleto bancário.

    O fator de vencimento reiniciou em 22/02/2025 (fator 1000); quando os dois
    ciclos são possíveis, usa a data mais próxima da ``referencia`` (hoje).
    """
    if not validar_boleto(linha_ou_codigo):
        raise ErroRPA("Boleto inválido (confira a linha digitável).")
    codigo = _codigo_barras_boleto(linha_ou_codigo)
    fator = int(codigo[5:9])
    vencimento = None
    if fator:
        hoje_ = referencia or date.today()
        candidatos = [date(1997, 10, 7) + timedelta(days=fator), date(2022, 5, 29) + timedelta(days=fator)]
        vencimento = min(candidatos, key=lambda c: abs((c - hoje_).days))
    return {
        "banco": codigo[:3],
        "moeda": codigo[3],
        "vencimento": vencimento,
        "valor": int(codigo[9:19]) / 100,
        "codigo_barras": codigo,
    }


def validar_url(url: str, exigir_https: bool = False) -> bool:
    """Valida uma URL http(s) com domínio."""
    from urllib.parse import urlparse

    partes = urlparse(str(url).strip())
    esquemas = {"https"} if exigir_https else {"http", "https"}
    host = partes.hostname or ""
    if partes.scheme not in esquemas or not host:
        return False
    return host == "localhost" or "." in host


def validar_uuid(valor: str) -> bool:
    import uuid

    try:
        uuid.UUID(str(valor))
        return True
    except ValueError:
        return False


def tipo_chave_pix(chave: str) -> str | None:
    """Identifica a chave Pix: ``cpf``, ``cnpj``, ``email``, ``telefone`` ou ``aleatoria`` (None se inválida)."""
    texto = str(chave).strip()
    if validar_uuid(texto):
        return "aleatoria"
    if "@" in texto:
        return "email" if validar_email(texto) else None
    if texto.startswith("+"):
        return "telefone" if re.fullmatch(r"\+55\d{10,11}", texto) else None
    digitos = limpar_digitos(texto)
    if len(digitos) == 11 and validar_cpf(digitos) and not re.search(r"[()]", texto):
        return "cpf"
    if len(digitos) == 14 and validar_cnpj(digitos):
        return "cnpj"
    if validar_telefone_br(texto):
        return "telefone"
    return None


def uf_por_codigo_ibge(codigo: str | int) -> str | None:
    """Sigla da UF pelo código IBGE (``35`` → ``'SP'``; aceita o código do município)."""
    return _UFS_IBGE.get(str(codigo)[:2])


__all__ = [
    "limpar_digitos",
    "validar_cpf",
    "formatar_cpf",
    "gerar_cpf",
    "validar_cnpj",
    "formatar_cnpj",
    "gerar_cnpj",
    "validar_cpf_ou_cnpj",
    "formatar_documento",
    "validar_cep",
    "formatar_cep",
    "validar_telefone_br",
    "formatar_telefone_br",
    "validar_email",
    "validar_data",
    "converter_data",
    "formatar_data_br",
    "adicionar_dias_uteis",
    "dias_uteis_entre",
    "proximo_dia_util",
    "idade",
    "formatar_moeda_br",
    "converter_moeda_br",
    "validar_pis",
    "formatar_pis",
    "validar_placa",
    "formatar_placa",
    "placa_para_mercosul",
    "validar_renavam",
    "validar_cartao_credito",
    "bandeira_cartao",
    "validar_chave_nfe",
    "dados_chave_nfe",
    "formatar_chave_nfe",
    "validar_boleto",
    "dados_boleto",
    "validar_url",
    "validar_uuid",
    "tipo_chave_pix",
    "uf_por_codigo_ibge",
]
