"""Tratamento de variáveis: valores padrão, conversões seguras, dicionários e listas.

Funções puras para o "meio do caminho" de um robô — limpar o que veio da tela,
da planilha ou da API antes de usar::

    from core.rpa import variaveis

    variaveis.valor_ou_padrao(None, "N/D")                       # 'N/D'
    variaveis.para_booleano("Sim")                               # True
    variaveis.obter_valor(resposta, "dados.itens[0].preco", 0)    # caminho seguro
    variaveis.dividir_em_lotes(range(10), 4)                     # [[0..3], [4..7], [8, 9]]
    variaveis.agrupar_por(pedidos, "cliente")                    # {'ACME': [...], ...}
"""

from __future__ import annotations

import copy
import json
import re
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from .erros import ErroRPA, logger

_VERDADEIROS = {"1", "true", "t", "sim", "s", "yes", "y", "verdadeiro", "v", "on", "ok", "x"}
_FALSOS = {"0", "false", "f", "nao", "não", "n", "no", "falso", "off", ""}
_PARTE_CAMINHO = re.compile(r"([^.\[\]]+)|\[(-?\d+)\]")


# ------------------------------------------------------------ vazios/padrão
def esta_vazio(valor: Any) -> bool:
    """``None``, texto só com espaços, lista/dict/conjunto vazio ou ``NaN`` = vazio."""
    if valor is None:
        return True
    if isinstance(valor, str):
        return not valor.strip()
    if isinstance(valor, float) and valor != valor:  # NaN
        return True
    if isinstance(valor, (list, tuple, dict, set, frozenset)):
        return len(valor) == 0
    return False


def valor_ou_padrao(valor: Any, padrao: Any = None) -> Any:
    """Devolve ``valor`` ou ``padrao`` quando ``valor`` estiver vazio."""
    return padrao if esta_vazio(valor) else valor


def primeiro_preenchido(*valores: Any, padrao: Any = None) -> Any:
    """Primeiro valor não vazio da lista (como ``COALESCE`` do SQL)."""
    return next((v for v in valores if not esta_vazio(v)), padrao)


# ------------------------------------------------------- conversões seguras
def para_texto(valor: Any, padrao: str = "") -> str:
    """Texto sem espaços nas pontas; ``None``/vazio vira ``padrao``. ``10.0`` vira ``'10'``."""
    if esta_vazio(valor):
        return padrao
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


def para_inteiro(valor: Any, padrao: int | None = 0) -> int | None:
    """Converte para ``int`` sem quebrar: ``'1.234'`` → 1234, ``'abc'`` → ``padrao``."""
    if isinstance(valor, bool):
        return int(valor)
    from .numeros import converter_numero

    try:
        return int(converter_numero(valor))
    except (ErroRPA, ValueError, TypeError, OverflowError):
        return padrao


def para_decimal(valor: Any, padrao: float | None = 0.0, casas: int | None = None) -> float | None:
    """Converte para ``float`` aceitando ``'R$ 1.234,56'``; inválido → ``padrao``."""
    from .numeros import arredondar, converter_numero

    try:
        numero = converter_numero(valor)
    except (ErroRPA, ValueError, TypeError):
        return padrao
    return arredondar(numero, casas) if casas is not None else numero


def para_booleano(valor: Any, padrao: bool | None = False) -> bool | None:
    """``'Sim'``, ``'S'``, ``'true'``, ``'1'``, ``'x'`` → True; ``'Não'``, ``'0'``, ``''`` → False."""
    if isinstance(valor, bool):
        return valor
    if valor is None:
        return padrao
    if isinstance(valor, (int, float)):
        return valor != 0
    texto = str(valor).strip().lower()
    if texto in _VERDADEIROS:
        return True
    if texto in _FALSOS:
        return False
    return padrao


def para_lista(valor: Any, separador: str | None = ",") -> list[Any]:
    """Garante uma lista: ``None`` → ``[]``; ``'a, b'`` → ``['a', 'b']``; ``5`` → ``[5]``."""
    if valor is None:
        return []
    if isinstance(valor, list):
        return valor
    if isinstance(valor, (tuple, set, frozenset, range)):
        return list(valor)
    if isinstance(valor, dict):
        return [valor]
    if isinstance(valor, str):
        texto = valor.strip()
        if texto.startswith("[") and texto.endswith("]"):
            try:
                carregado = json.loads(texto)
                if isinstance(carregado, list):
                    return carregado
            except ValueError:
                pass
        if not texto:
            return []
        if separador is None:
            return [texto]
        return [parte.strip() for parte in texto.split(separador) if parte.strip()]
    return [valor]


def ler_json(texto: Any, padrao: Any = None) -> Any:
    """``json.loads`` que não quebra: texto inválido → ``padrao``; dict/list passam direto."""
    if isinstance(texto, (dict, list)):
        return texto
    try:
        return json.loads(str(texto))
    except (ValueError, TypeError):
        return padrao


def para_json(valor: Any, indentar: int | None = 2) -> str:
    """Texto JSON legível (acentos preservados; datas/Decimal viram texto)."""
    return json.dumps(valor, ensure_ascii=False, indent=indentar, default=str)


def tipo_da_variavel(valor: Any) -> str:
    """Nome amigável do tipo: ``texto``, ``inteiro``, ``decimal``, ``lista``, ``dicionário``…"""
    nomes = {
        bool: "booleano",
        int: "inteiro",
        float: "decimal",
        str: "texto",
        list: "lista",
        tuple: "tupla",
        dict: "dicionário",
        set: "conjunto",
        type(None): "vazio",
    }
    return nomes.get(type(valor), type(valor).__name__)


# ------------------------------------------------------- caminhos em dicts
def _partes(caminho: str) -> list[str | int]:
    partes: list[str | int] = []
    for chave, indice in _PARTE_CAMINHO.findall(str(caminho)):
        partes.append(int(indice) if indice else chave)
    if not partes:
        raise ErroRPA(f"Caminho inválido: '{caminho}'")
    return partes


def obter_valor(dados: Any, caminho: str, padrao: Any = None) -> Any:
    """Lê ``'cliente.enderecos[0].cep'`` de dicts/listas sem ``KeyError``/``IndexError``."""
    atual = dados
    for parte in _partes(caminho):
        try:
            if isinstance(parte, int) or isinstance(atual, dict):
                atual = atual[parte]
            else:
                atual = getattr(atual, parte)
        except (KeyError, IndexError, TypeError, AttributeError):
            return padrao
    return atual


def definir_valor(dados: dict[str, Any], caminho: str, valor: Any) -> dict[str, Any]:
    """Grava ``valor`` em ``'a.b.c'`` criando os níveis que faltarem (altera e devolve ``dados``)."""
    partes = _partes(caminho)
    atual: Any = dados
    for parte, proxima in zip(partes, partes[1:], strict=False):
        vazio_proximo: Any = [] if isinstance(proxima, int) else {}
        if isinstance(parte, int):
            if not isinstance(atual, list):
                raise ErroRPA(f"'{caminho}': [{parte}] aplicado em algo que não é lista.")
            if parte == len(atual):
                atual.append(vazio_proximo)
            elif not isinstance(atual[parte], (dict, list)):
                atual[parte] = vazio_proximo
            atual = atual[parte]
            continue
        if parte not in atual or not isinstance(atual[parte], (dict, list)):
            atual[parte] = vazio_proximo
        atual = atual[parte]
    ultima = partes[-1]
    if isinstance(ultima, int) and isinstance(atual, list) and ultima == len(atual):
        atual.append(valor)
    else:
        atual[ultima] = valor
    return dados


def achatar_dicionario(dados: dict[str, Any], separador: str = ".", prefixo: str = "") -> dict[str, Any]:
    """``{'a': {'b': 1}, 'l': [1, 2]}`` → ``{'a.b': 1, 'l[0]': 1, 'l[1]': 2}`` (bom para planilhas)."""
    plano: dict[str, Any] = {}
    for chave, valor in dados.items():
        nome = f"{prefixo}{separador}{chave}" if prefixo else str(chave)
        if isinstance(valor, dict) and valor:
            plano.update(achatar_dicionario(valor, separador, nome))
        elif isinstance(valor, list) and valor:
            for indice, item in enumerate(valor):
                chave_item = f"{nome}[{indice}]"
                if isinstance(item, dict):
                    plano.update(achatar_dicionario(item, separador, chave_item))
                else:
                    plano[chave_item] = item
        else:
            plano[nome] = valor
    return plano


def desachatar_dicionario(dados: dict[str, Any]) -> dict[str, Any]:
    """Inverso de :func:`achatar_dicionario` (separador ``.``)."""
    resultado: dict[str, Any] = {}
    for caminho in sorted(dados, key=lambda c: [str(p) for p in _partes(c)]):
        definir_valor(resultado, caminho, dados[caminho])
    return resultado


def mesclar_dicionarios(*dicionarios: dict[str, Any], profundo: bool = True) -> dict[str, Any]:
    """Junta dicionários; os últimos ganham. ``profundo`` mescla os níveis internos também."""
    resultado: dict[str, Any] = {}
    for dicionario in dicionarios:
        for chave, valor in (dicionario or {}).items():
            if profundo and isinstance(valor, dict) and isinstance(resultado.get(chave), dict):
                resultado[chave] = mesclar_dicionarios(resultado[chave], valor)
            else:
                resultado[chave] = copy.deepcopy(valor)
    return resultado


def filtrar_chaves(dados: dict[str, Any], chaves: Iterable[str]) -> dict[str, Any]:
    """Mantém só as chaves pedidas (na ordem pedida)."""
    return {chave: dados[chave] for chave in chaves if chave in dados}


def remover_chaves(dados: dict[str, Any], chaves: Iterable[str]) -> dict[str, Any]:
    remover = set(chaves)
    return {chave: valor for chave, valor in dados.items() if chave not in remover}


def renomear_chaves(dados: dict[str, Any], de_para: dict[str, str]) -> dict[str, Any]:
    """Troca nomes de chaves (``{'nome_antigo': 'nome_novo'}``)."""
    return {de_para.get(chave, chave): valor for chave, valor in dados.items()}


def remover_vazios(dados: Any, profundo: bool = True) -> Any:
    """Tira ``None``/``''``/listas e dicts vazios de dicts e listas."""
    if isinstance(dados, dict):
        limpo = {k: remover_vazios(v) if profundo else v for k, v in dados.items()}
        return {k: v for k, v in limpo.items() if not esta_vazio(v)}
    if isinstance(dados, list):
        limpo = [remover_vazios(v) if profundo else v for v in dados]
        return [v for v in limpo if not esta_vazio(v)]
    return dados


def inverter_dicionario(dados: dict[Any, Any]) -> dict[Any, Any]:
    """``{'a': 1}`` → ``{1: 'a'}``."""
    return {valor: chave for chave, valor in dados.items()}


def comparar_dicionarios(antes: dict[str, Any], depois: dict[str, Any]) -> dict[str, Any]:
    """O que mudou: ``{'adicionados': {...}, 'removidos': {...}, 'alterados': {chave: (antes, depois)}}``."""
    plano_a, plano_b = achatar_dicionario(antes or {}), achatar_dicionario(depois or {})
    return {
        "adicionados": {k: plano_b[k] for k in plano_b.keys() - plano_a.keys()},
        "removidos": {k: plano_a[k] for k in plano_a.keys() - plano_b.keys()},
        "alterados": {k: (plano_a[k], plano_b[k]) for k in plano_a.keys() & plano_b.keys() if plano_a[k] != plano_b[k]},
    }


# ------------------------------------------------------------------ listas
def _chave(item: Any, campo: str | Callable[[Any], Any]) -> Any:
    return campo(item) if callable(campo) else obter_valor(item, campo)


def dividir_em_lotes(itens: Iterable[Any], tamanho: int) -> list[list[Any]]:
    """Quebra em lotes de ``tamanho`` (ex.: enviar 100 registros por vez à API)."""
    if tamanho < 1:
        raise ErroRPA("tamanho do lote deve ser 1 ou mais.")
    lista = list(itens)
    lotes = [lista[i : i + tamanho] for i in range(0, len(lista), tamanho)]
    logger.debug(f"{len(lista)} item(ns) em {len(lotes)} lote(s) de até {tamanho}.")
    return lotes


def remover_duplicados(itens: Iterable[Any], campo: str | Callable[[Any], Any] | None = None) -> list[Any]:
    """Remove repetidos mantendo a ordem (``campo`` compara por uma chave do dict)."""
    vistos: list[Any] = []
    resultado = []
    for item in itens:
        chave = _chave(item, campo) if campo else item
        marca = json.dumps(chave, sort_keys=True, default=str) if isinstance(chave, (dict, list)) else chave
        if marca in vistos:
            continue
        vistos.append(marca)
        resultado.append(item)
    return resultado


def achatar_lista(itens: Iterable[Any]) -> list[Any]:
    """``[1, [2, [3, 4]], 5]`` → ``[1, 2, 3, 4, 5]``."""
    resultado: list[Any] = []
    for item in itens:
        if isinstance(item, (list, tuple)):
            resultado.extend(achatar_lista(item))
        else:
            resultado.append(item)
    return resultado


def agrupar_por(itens: Iterable[Any], campo: str | Callable[[Any], Any]) -> dict[Any, list[Any]]:
    """Agrupa dicts por um campo: ``{'SP': [...], 'RJ': [...]}``."""
    grupos: dict[Any, list[Any]] = {}
    for item in itens:
        grupos.setdefault(_chave(item, campo), []).append(item)
    return grupos


def ordenar_por(itens: Iterable[Any], campo: str | Callable[[Any], Any], decrescente: bool = False) -> list[Any]:
    """Ordena dicts por um campo; itens sem o campo ficam no fim."""
    from .numeros import converter_numero, e_numero

    def ordem(item: Any) -> tuple[int, Any]:
        valor = _chave(item, campo)
        if isinstance(valor, (int, float)) and not isinstance(valor, bool):
            return (0, valor)
        if isinstance(valor, str) and e_numero(valor) and any(c.isdigit() for c in valor):
            return (0, converter_numero(valor))
        return (1, str(valor).lower())

    lista = list(itens)
    com = [i for i in lista if not esta_vazio(_chave(i, campo))]
    sem = [i for i in lista if esta_vazio(_chave(i, campo))]
    return sorted(com, key=ordem, reverse=decrescente) + sem


def filtrar_por(itens: Iterable[Any], **condicoes: Any) -> list[Any]:
    """Filtra dicts por igualdade: ``filtrar_por(pedidos, status="aberto", uf="SP")``."""
    return [i for i in itens if all(obter_valor(i, c) == v for c, v in condicoes.items())]


def contar_ocorrencias(itens: Iterable[Any], campo: str | Callable[[Any], Any] | None = None) -> dict[Any, int]:
    """Quantas vezes cada valor aparece (mais frequentes primeiro)."""
    valores = [_chave(i, campo) if campo else i for i in itens]
    return dict(Counter(valores).most_common())


def somar_campo(itens: Iterable[Any], campo: str, casas: int = 2) -> float:
    """Soma um campo numérico de uma lista de dicts (aceita ``'1.234,56'``)."""
    from .numeros import somar

    return somar((obter_valor(i, campo) for i in itens), casas)


def extrair_campo(itens: Iterable[Any], campo: str, ignorar_vazios: bool = False) -> list[Any]:
    """Lista com o valor de um campo de cada item (``[p['id'] for p in pedidos]``)."""
    valores = [obter_valor(i, campo) for i in itens]
    return [v for v in valores if not esta_vazio(v)] if ignorar_vazios else valores


def diferenca_listas(a: Iterable[Any], b: Iterable[Any]) -> list[Any]:
    """Itens de ``a`` que não estão em ``b`` (mantém a ordem de ``a``)."""
    em_b = list(b)
    return [item for item in a if item not in em_b]


def intersecao_listas(a: Iterable[Any], b: Iterable[Any]) -> list[Any]:
    """Itens presentes nas duas listas (ordem de ``a``, sem repetir)."""
    em_b = list(b)
    return remover_duplicados(item for item in a if item in em_b)


def primeiro(itens: Iterable[Any], padrao: Any = None, **condicoes: Any) -> Any:
    """Primeiro item (que atende às ``condicoes``), ou ``padrao``."""
    for item in itens:
        if all(obter_valor(item, c) == v for c, v in condicoes.items()):
            return item
    return padrao


def ultimo(itens: Iterable[Any], padrao: Any = None) -> Any:
    lista = list(itens)
    return lista[-1] if lista else padrao


def zipar_para_dicionarios(cabecalho: Iterable[str], linhas: Iterable[Iterable[Any]]) -> list[dict[str, Any]]:
    """``(['nome', 'uf'], [['Ana', 'SP']])`` → ``[{'nome': 'Ana', 'uf': 'SP'}]``."""
    colunas = list(cabecalho)
    return [dict(zip(colunas, linha, strict=False)) for linha in linhas]
