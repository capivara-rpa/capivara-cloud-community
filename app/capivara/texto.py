"""Utilidades de texto para limpar, extrair e comparar dados.

São funções puras (sem navegador/rede) úteis em qualquer fluxo::

    from core.rpa import texto

    texto.slug("Relatório de Clientes 2026")
    # 'relatorio-de-clientes-2026'

    texto.extrair_emails("fale com a@b.com ou c@d.com")
    # ['a@b.com', 'c@d.com']
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from .erros import ErroRPA, logger

_ESPACOS = re.compile(r"\s+")
_NUMEROS = re.compile(r"\d+")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"https?://[^\s<>\"']+")
_CONECTORES = {"de", "da", "das", "do", "dos", "e", "em", "na", "nas", "no", "nos"}


def limpar_texto(texto: str, reduzir_espacos: bool = True) -> str:
    """Remove caracteres de controle e espaços sobrando nas pontas."""
    limpo = "".join(
        caractere
        for caractere in str(texto)
        if caractere in "\n\t" or unicodedata.category(caractere)[0] != "C"
    ).strip()
    if reduzir_espacos:
        limpo = _ESPACOS.sub(" ", limpo)
    logger.debug(f"Texto limpo ({len(str(texto))} -> {len(limpo)} caracteres)")
    return limpo


def remover_acentos(texto: str) -> str:
    """Troca letras acentuadas pelas versões sem acento."""
    decomposto = unicodedata.normalize("NFD", str(texto))
    return "".join(c for c in decomposto if unicodedata.category(c) != "Mn")


def normalizar_espacos(texto: str) -> str:
    """Junta espaços, tabs e quebras de linha em um único espaço."""
    return _ESPACOS.sub(" ", str(texto)).strip()


def slug(texto: str, separador: str = "-") -> str:
    """Gera um identificador amigável para URL/arquivo.

    ``slug("Relatório de Clientes 2026")`` -> ``"relatorio-de-clientes-2026"``.
    """
    base = remover_acentos(str(texto)).lower()
    base = re.sub(r"[^a-z0-9]+", separador, base)
    return base.strip(separador)


def capitalizar_nome(nome: str) -> str:
    """Capitaliza nomes preservando conectores (de, da, dos...)."""
    palavras = normalizar_espacos(nome).lower().split()
    resultado = [
        palavra if indice and palavra in _CONECTORES else palavra.capitalize()
        for indice, palavra in enumerate(palavras)
    ]
    return " ".join(resultado)


def extrair_numeros(texto: str) -> list[str]:
    """Extrai todos os grupos de dígitos encontrados no texto."""
    return _NUMEROS.findall(str(texto))


def extrair_emails(texto: str) -> list[str]:
    """Extrai e-mails únicos (preservando a ordem de aparição)."""
    return list(dict.fromkeys(_EMAIL.findall(str(texto))))


def extrair_urls(texto: str) -> list[str]:
    """Extrai URLs http/https únicas de um texto."""
    return list(dict.fromkeys(_URL.findall(str(texto))))


def mascarar_email(email: str) -> str:
    """Mascara um e-mail para logs: ``arthur@x.com`` -> ``a***@x.com``."""
    email = str(email).strip()
    if "@" not in email:
        raise ErroRPA(f"E-mail inválido para mascarar: {email!r}")
    usuario, dominio = email.split("@", 1)
    if len(usuario) <= 1:
        mascarado = "*"
    else:
        mascarado = usuario[0] + "*" * max(1, len(usuario) - 2) + usuario[-1]
    return f"{mascarado}@{dominio}"


def contar_palavras(texto: str) -> int:
    """Conta palavras (sequências separadas por espaço)."""
    return len(normalizar_espacos(texto).split())


def similaridade(texto_a: str, texto_b: str) -> float:
    """Retorna a similaridade entre dois textos (0.0 a 1.0)."""
    return SequenceMatcher(None, str(texto_a).lower(), str(texto_b).lower()).ratio()


def encontrar_padrao(texto: str, padrao: str, grupo: int = 0) -> list[str]:
    """Retorna todas as ocorrências de uma expressão regular.

    ``grupo`` escolhe o grupo de captura (0 = ocorrência inteira).
    """
    try:
        return [ocorrencia.group(grupo) for ocorrencia in re.finditer(padrao, str(texto))]
    except re.error as erro:
        raise ErroRPA(f"Expressão regular inválida: {erro}") from erro


def substituir_padrao(texto: str, padrao: str, substituto: str, contar: int = 0) -> str:
    """Substitui ocorrências de uma expressão regular.

    ``contar=0`` substitui todas; ``contar=1`` só a primeira.
    """
    try:
        return re.sub(padrao, substituto, str(texto), count=contar)
    except re.error as erro:
        raise ErroRPA(f"Expressão regular inválida: {erro}") from erro


def truncar_texto(texto: str, limite: int = 80, sufixo: str = "...") -> str:
    """Corta um texto no limite, adicionando sufixo quando necessário."""
    if limite < 1:
        raise ErroRPA("O limite precisa ser maior que zero.")
    texto = str(texto)
    if len(texto) <= limite:
        return texto
    return texto[: max(0, limite - len(sufixo))].rstrip() + sufixo


# ----------------------------------------------------------------------
# Extração de dados brasileiros e conversões de formato
# ----------------------------------------------------------------------
_CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)")
_CEP = re.compile(r"(?<!\d)\d{5}-?\d{3}(?!\d)")
_TELEFONE = re.compile(r"(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}(?!\d)")
_DATA = re.compile(r"(?<!\d)(\d{2}[/.-]\d{2}[/.-]\d{4}|\d{4}-\d{2}-\d{2})(?!\d)")
_MOEDA = re.compile(r"R\$\s?-?\d{1,3}(?:\.\d{3})*(?:,\d{2})?|R\$\s?-?\d+(?:,\d{2})?")
_TAGS = re.compile(r"<[^>]+>")
_PALAVRAS = re.compile(r"[A-Za-zÀ-ÿ0-9]+")


def _so_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor)


def extrair_cpfs(texto: str, apenas_digitos: bool = True) -> list[str]:
    """CPFs encontrados no texto (com ou sem pontuação). Não valida dígitos."""
    achados = [m.group(0) for m in _CPF.finditer(str(texto)) if len(_so_digitos(m.group(0))) == 11]
    return [_so_digitos(a) for a in achados] if apenas_digitos else achados


def extrair_cnpjs(texto: str, apenas_digitos: bool = True) -> list[str]:
    """CNPJs encontrados no texto (com ou sem pontuação). Não valida dígitos."""
    achados = [m.group(0) for m in _CNPJ.finditer(str(texto))]
    return [_so_digitos(a) for a in achados] if apenas_digitos else achados


def extrair_ceps(texto: str) -> list[str]:
    """CEPs (8 dígitos) encontrados no texto, sem hífen."""
    return [_so_digitos(m.group(0)) for m in _CEP.finditer(str(texto))]


def extrair_telefones(texto: str) -> list[str]:
    """Telefones brasileiros com DDD (só dígitos, sem o 55)."""
    resultado = []
    for achado in _TELEFONE.findall(str(texto)):
        digitos = _so_digitos(achado)
        if len(digitos) in (12, 13) and digitos.startswith("55"):
            digitos = digitos[2:]
        if len(digitos) in (10, 11):
            resultado.append(digitos)
    return resultado


def extrair_datas(texto: str) -> list[str]:
    """Datas ``dd/mm/aaaa``, ``dd-mm-aaaa``, ``dd.mm.aaaa`` ou ``aaaa-mm-dd`` do texto."""
    return _DATA.findall(str(texto))


def extrair_valores_monetarios(texto: str) -> list[float]:
    """``'Total R$ 1.234,56 e frete R$ 10,00'`` → ``[1234.56, 10.0]``."""
    valores = []
    for achado in _MOEDA.findall(str(texto)):
        numero = achado.replace("R$", "").strip().replace(".", "").replace(",", ".")
        try:
            valores.append(float(numero))
        except ValueError:
            continue
    return valores


def extrair_entre(texto: str, inicio: str, fim: str, todos: bool = False) -> str | list[str] | None:
    """Trecho entre dois marcadores: ``extrair_entre('Pedido: 123;', 'Pedido:', ';')`` → ``'123'``."""
    padrao = re.compile(re.escape(inicio) + r"(.*?)" + re.escape(fim), re.DOTALL)
    achados = [a.strip() for a in padrao.findall(str(texto))]
    if todos:
        return achados
    return achados[0] if achados else None


def extrair_apos(texto: str, marcador: str, ate_fim_da_linha: bool = True) -> str | None:
    """Texto depois de um rótulo: ``extrair_apos('CNPJ: 12.345...\nNome', 'CNPJ:')``."""
    texto = str(texto)
    posicao = texto.find(marcador)
    if posicao < 0:
        return None
    resto = texto[posicao + len(marcador) :]
    if ate_fim_da_linha:
        resto = resto.splitlines()[0] if resto.splitlines() else ""
    return resto.strip()


def remover_html(texto: str) -> str:
    """Tira as tags HTML e decodifica entidades (``&amp;`` → ``&``)."""
    import html

    return normalizar_espacos(html.unescape(_TAGS.sub(" ", str(texto))))


def remover_caracteres_especiais(texto: str, manter: str = " ") -> str:
    """Deixa só letras, números e os caracteres de ``manter`` (acentos preservados)."""
    permitidos = set(manter)
    return "".join(c for c in str(texto) if c.isalnum() or c in permitidos)


def apenas_letras(texto: str, manter_espacos: bool = True) -> str:
    return "".join(c for c in str(texto) if c.isalpha() or (manter_espacos and c == " "))


def preencher_esquerda(texto: str | int, tamanho: int, caractere: str = "0") -> str:
    """``preencher_esquerda(42, 6)`` → ``'000042'``."""
    return str(texto).rjust(tamanho, caractere)


def preencher_direita(texto: str | int, tamanho: int, caractere: str = " ") -> str:
    """Completa à direita (layouts de arquivo posicional, ex.: CNAB)."""
    return str(texto).ljust(tamanho, caractere)


def campo_posicional(texto: str | int, tamanho: int, numerico: bool = False) -> str:
    """Campo de tamanho fixo: números com zeros à esquerda, texto com espaços à direita (corta o excesso)."""
    if numerico:
        return re.sub(r"\D", "", str(texto)).rjust(tamanho, "0")[-tamanho:]
    return remover_acentos(str(texto)).upper().ljust(tamanho)[:tamanho]


def para_snake_case(texto: str) -> str:
    """``'Valor Total do Pedido'`` → ``'valor_total_do_pedido'``."""
    partes = _PALAVRAS.findall(remover_acentos(re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(texto))))
    return "_".join(p.lower() for p in partes)


def para_camel_case(texto: str) -> str:
    """``'valor total do pedido'`` → ``'valorTotalDoPedido'``."""
    partes = para_snake_case(texto).split("_")
    return partes[0] + "".join(p.capitalize() for p in partes[1:]) if partes and partes[0] else ""


def para_titulo(texto: str) -> str:
    """Título com conectores em minúsculo (``'RELATÓRIO DE VENDAS'`` → ``'Relatório de Vendas'``)."""
    return capitalizar_nome(texto)


def iniciais(texto: str, maximo: int = 2) -> str:
    """``'Arthur de Faria Santos'`` → ``'AS'`` (ignora conectores)."""
    palavras = [p for p in str(texto).split() if p.lower() not in _CONECTORES]
    if not palavras:
        return ""
    escolhidas = palavras if len(palavras) <= maximo else [*palavras[: maximo - 1], palavras[-1]]
    return "".join(p[0].upper() for p in escolhidas)


def contar_ocorrencias(texto: str, trecho: str, ignorar_maiusculas: bool = True) -> int:
    """Quantas vezes ``trecho`` aparece no texto."""
    if not trecho:
        return 0
    base, procura = (str(texto).lower(), trecho.lower()) if ignorar_maiusculas else (str(texto), trecho)
    return base.count(procura)


def contem_algum(texto: str, termos: list[str], ignorar_acentos: bool = True) -> bool:
    """Diz se o texto contém algum dos termos (sem diferenciar maiúsculas/acentos)."""
    base = remover_acentos(str(texto)).lower() if ignorar_acentos else str(texto).lower()
    for termo in termos:
        alvo = remover_acentos(termo).lower() if ignorar_acentos else termo.lower()
        if alvo in base:
            return True
    return False


def quebrar_linhas(texto: str, largura: int = 80) -> list[str]:
    """Quebra um texto longo em linhas de até ``largura`` caracteres (sem cortar palavras)."""
    import textwrap

    return textwrap.wrap(str(texto), largura)


def mascarar_texto(texto: str, visiveis: int = 4, caractere: str = "*", no_inicio: bool = False) -> str:
    """``mascarar_texto('12345678900')`` → ``'*******8900'`` (útil em logs)."""
    texto = str(texto)
    if len(texto) <= visiveis:
        return caractere * len(texto)
    if no_inicio:
        return texto[:visiveis] + caractere * (len(texto) - visiveis)
    return caractere * (len(texto) - visiveis) + texto[-visiveis:]


def mascarar_documento(documento: str) -> str:
    """CPF/CNPJ mascarado no padrão LGPD: ``'***.456.789-**'`` / ``'12.***.***/0001-**'``."""
    digitos = _so_digitos(str(documento))
    if len(digitos) == 11:
        return f"***.{digitos[3:6]}.{digitos[6:9]}-**"
    if len(digitos) == 14:
        return f"{digitos[:2]}.***.***/{digitos[8:12]}-**"
    return mascarar_texto(digitos)


__all__ = [
    "limpar_texto",
    "remover_acentos",
    "normalizar_espacos",
    "slug",
    "capitalizar_nome",
    "extrair_numeros",
    "extrair_emails",
    "extrair_urls",
    "mascarar_email",
    "contar_palavras",
    "similaridade",
    "encontrar_padrao",
    "substituir_padrao",
    "truncar_texto",
    "extrair_cpfs",
    "extrair_cnpjs",
    "extrair_ceps",
    "extrair_telefones",
    "extrair_datas",
    "extrair_valores_monetarios",
    "extrair_entre",
    "extrair_apos",
    "remover_html",
    "remover_caracteres_especiais",
    "apenas_letras",
    "preencher_esquerda",
    "preencher_direita",
    "campo_posicional",
    "para_snake_case",
    "para_camel_case",
    "para_titulo",
    "iniciais",
    "contar_ocorrencias",
    "contem_algum",
    "quebrar_linhas",
    "mascarar_texto",
    "mascarar_documento",
]
