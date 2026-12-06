"""Nós de funções Capivara: Datas, Números, Variáveis, Texto, Documentos BR e Fiscal.

Cada ação é declarada uma vez em ``_ACOES_*`` com a função que executa e os
campos que usa; o catálogo (campos com ``mostrar_se``) é gerado a partir disso.
As funções vêm de ``app/capivara`` (cópia das funções puras do capivara-rpa).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .capivara import datas, fiscal, numeros, texto, validacao, variaveis
from .template import json_ou_texto

Config = dict[str, Any]


@dataclass(frozen=True)
class Acao:
    executar: Callable[[Config], Any]
    campos: tuple[str, ...] = ("entrada",)


# ------------------------------------------------------------- leitura
def _bruto(c: Config, nome: str = "entrada") -> Any:
    valor = c.get(nome)
    return None if valor in (None, "") else valor


def _json(c: Config, nome: str = "entrada") -> Any:
    valor = _bruto(c, nome)
    return json_ou_texto(valor, valor) if isinstance(valor, str) else valor


def _texto(c: Config, nome: str = "entrada") -> str:
    valor = _bruto(c, nome)
    return "" if valor is None else str(valor)


def _int(c: Config, nome: str, padrao: int | None = None) -> int:
    valor = variaveis.para_inteiro(_bruto(c, nome), None)
    if valor is None:
        if padrao is None:
            raise ValueError(f"Informe um número inteiro em '{nome}'.")
        return padrao
    return valor


def _num(c: Config, nome: str, padrao: float | None = None) -> float:
    valor = variaveis.para_decimal(_bruto(c, nome), None)
    if valor is None:
        if padrao is None:
            raise ValueError(f"Informe um número em '{nome}'.")
        return padrao
    return valor


def _lista(c: Config, nome: str = "entrada") -> list[Any]:
    return variaveis.para_lista(_json(c, nome))


def _dict(c: Config, nome: str = "entrada") -> dict[str, Any]:
    valor = _json(c, nome)
    if valor is None:
        return {}
    if not isinstance(valor, dict):
        raise ValueError(f"'{nome}' precisa ser um objeto JSON.")
    return valor


def _casas(c: Config) -> int:
    return max(0, min(_int(c, "casas", 2), 10))


def _feriados(c: Config) -> list[str]:
    return [str(f) for f in _lista(c, "feriados_extras")]


def _data(c: Config, nome: str = "entrada") -> Any:
    return _bruto(c, nome)


# ------------------------------------------------------------ datas
_D = ("entrada",)
_DF = ("entrada", "feriados_extras")
_ACOES_DATAS: dict[str, Acao] = {
    "hoje": Acao(lambda c: datas.hoje(), ()),
    "agora": Acao(lambda c: datas.agora(), ()),
    "formatar": Acao(
        lambda c: datas.formatar_data(_data(c) or datas.agora(), c.get("formato") or "%d/%m/%Y"),
        ("entrada", "formato"),
    ),
    "converter_para_iso": Acao(lambda c: datas.data_iso(_data(c)), _D),
    "por_extenso": Acao(lambda c: datas.data_por_extenso(_data(c)), _D),
    "por_extenso_com_dia_semana": Acao(
        lambda c: datas.data_por_extenso(_data(c), com_dia_semana=True), _D
    ),
    "nome_dia_semana": Acao(lambda c: datas.nome_dia_semana(_data(c)), _D),
    "nome_mes": Acao(
        lambda c: datas.nome_mes(_int(c, "entrada") if str(_texto(c)).isdigit() else _data(c)), _D
    ),
    "competencia": Acao(lambda c: datas.competencia(_data(c)), _D),
    "competencia_anterior": Acao(lambda c: datas.competencia_anterior(_data(c)), _D),
    "timestamp": Acao(lambda c: datas.timestamp(_data(c)), _D),
    "adicionar_dias": Acao(
        lambda c: datas.adicionar_dias(_data(c) or datas.hoje(), _int(c, "parametro")),
        ("entrada", "parametro"),
    ),
    "adicionar_semanas": Acao(
        lambda c: datas.adicionar_semanas(_data(c) or datas.hoje(), _int(c, "parametro")),
        ("entrada", "parametro"),
    ),
    "adicionar_meses": Acao(
        lambda c: datas.adicionar_meses(_data(c) or datas.hoje(), _int(c, "parametro")),
        ("entrada", "parametro"),
    ),
    "adicionar_anos": Acao(
        lambda c: datas.adicionar_anos(_data(c) or datas.hoje(), _int(c, "parametro")),
        ("entrada", "parametro"),
    ),
    "adicionar_horas": Acao(
        lambda c: datas.adicionar_horas(_data(c) or datas.agora(), _num(c, "parametro")),
        ("entrada", "parametro"),
    ),
    "adicionar_minutos": Acao(
        lambda c: datas.adicionar_minutos(_data(c) or datas.agora(), _num(c, "parametro")),
        ("entrada", "parametro"),
    ),
    "diferenca_em_dias": Acao(
        lambda c: datas.diferenca_em_dias(_data(c), _data(c, "parametro") or datas.hoje()),
        ("entrada", "parametro"),
    ),
    "diferenca_em_meses": Acao(
        lambda c: datas.diferenca_em_meses(_data(c), _data(c, "parametro") or datas.hoje()),
        ("entrada", "parametro"),
    ),
    "diferenca_em_horas": Acao(
        lambda c: datas.diferenca_em_horas(_data(c), _data(c, "parametro") or datas.agora()),
        ("entrada", "parametro"),
    ),
    "esta_entre": Acao(
        lambda c: datas.esta_entre(_data(c), _data(c, "parametro"), _data(c, "parametro2")),
        ("entrada", "parametro", "parametro2"),
    ),
    "venceu": Acao(lambda c: datas.venceu(_data(c)), _D),
    "dias_para_vencer": Acao(lambda c: datas.dias_para_vencer(_data(c)), _D),
    "primeiro_dia_do_mes": Acao(lambda c: datas.primeiro_dia_do_mes(_data(c)), _D),
    "ultimo_dia_do_mes": Acao(lambda c: datas.ultimo_dia_do_mes(_data(c)), _D),
    "inicio_da_semana": Acao(lambda c: datas.inicio_da_semana(_data(c)), _D),
    "fim_da_semana": Acao(lambda c: datas.fim_da_semana(_data(c)), _D),
    "trimestre": Acao(lambda c: datas.trimestre(_data(c)), _D),
    "semana_do_ano": Acao(lambda c: datas.semana_do_ano(_data(c)), _D),
    "intervalo_de_datas": Acao(
        lambda c: datas.intervalo_de_datas(_data(c), _data(c, "parametro")),
        ("entrada", "parametro"),
    ),
    "e_feriado": Acao(lambda c: datas.e_feriado(_data(c), _feriados(c)), _DF),
    "e_dia_util": Acao(lambda c: datas.e_dia_util(_data(c), _feriados(c)), _DF),
    "e_fim_de_semana": Acao(lambda c: datas.e_fim_de_semana(_data(c)), _D),
    "feriados_do_ano": Acao(
        lambda c: datas.feriados_do_ano(_int(c, "entrada", datas.hoje().year), _feriados(c)), _DF
    ),
    "somar_dias_uteis": Acao(
        lambda c: datas.somar_dias_uteis(
            _data(c) or datas.hoje(), _int(c, "parametro"), _feriados(c)
        ),
        ("entrada", "parametro", "feriados_extras"),
    ),
    "contar_dias_uteis": Acao(
        lambda c: datas.contar_dias_uteis(_data(c), _data(c, "parametro"), _feriados(c)),
        ("entrada", "parametro", "feriados_extras"),
    ),
    "proximo_dia_util": Acao(lambda c: datas.proximo_dia_util(_data(c), False, _feriados(c)), _DF),
    "proximo_dia_util_incluindo_hoje": Acao(
        lambda c: datas.proximo_dia_util(_data(c), True, _feriados(c)), _DF
    ),
    "dia_util_anterior": Acao(lambda c: datas.dia_util_anterior(_data(c), _feriados(c)), _DF),
    "primeiro_dia_util_do_mes": Acao(
        lambda c: datas.primeiro_dia_util_do_mes(*_ano_mes(c), _feriados(c)), _DF
    ),
    "ultimo_dia_util_do_mes": Acao(
        lambda c: datas.ultimo_dia_util_do_mes(*_ano_mes(c), _feriados(c)), _DF
    ),
    "enesimo_dia_util_do_mes": Acao(
        lambda c: datas.enesimo_dia_util_do_mes(_int(c, "parametro"), *_ano_mes(c), _feriados(c)),
        ("entrada", "parametro", "feriados_extras"),
    ),
    "duracao_legivel": Acao(lambda c: datas.duracao_legivel(_num(c, "entrada")), _D),
}


def _ano_mes(c: Config) -> tuple[int, int]:
    base = datas.para_data(_data(c)) if _data(c) else datas.hoje()
    return base.year, base.month


# ----------------------------------------------------------- números
_N = ("entrada",)
_NC = ("entrada", "casas")
_ACOES_NUMEROS: dict[str, Acao] = {
    "converter": Acao(lambda c: numeros.converter_numero(_bruto(c)), _N),
    "converter_inteiro": Acao(lambda c: numeros.converter_inteiro(_bruto(c)), _N),
    "e_numero": Acao(lambda c: numeros.e_numero(_bruto(c)), _N),
    "formatar": Acao(lambda c: numeros.formatar_numero(_bruto(c), _casas(c)), _NC),
    "formatar_moeda": Acao(lambda c: numeros.formatar_moeda(_bruto(c), casas=_casas(c)), _NC),
    "formatar_percentual": Acao(lambda c: numeros.formatar_percentual(_bruto(c), _casas(c)), _NC),
    "formatar_percentual_ja_em_porcentagem": Acao(
        lambda c: numeros.formatar_percentual(_bruto(c), _casas(c), True), _NC
    ),
    "formatar_bytes": Acao(lambda c: numeros.formatar_bytes(_num(c, "entrada")), _N),
    "formatar_compacto": Acao(lambda c: numeros.formatar_numero_compacto(_bruto(c)), _N),
    "preencher_zeros": Acao(
        lambda c: numeros.preencher_zeros(_texto(c), _int(c, "parametro")), ("entrada", "parametro")
    ),
    "arredondar": Acao(lambda c: numeros.arredondar(_bruto(c), _casas(c)), _NC),
    "arredondar_bancario": Acao(
        lambda c: numeros.arredondar(_bruto(c), _casas(c), "bancario"), _NC
    ),
    "truncar": Acao(lambda c: numeros.truncar(_bruto(c), _casas(c)), _NC),
    "limitar": Acao(
        lambda c: numeros.limitar(
            _bruto(c), _num(c, "parametro", float("-inf")), _num(c, "parametro2", float("inf"))
        ),
        ("entrada", "parametro", "parametro2"),
    ),
    "calcular_percentual": Acao(
        lambda c: numeros.calcular_percentual(_bruto(c), _bruto(c, "parametro"), _casas(c)),
        ("entrada", "parametro", "casas"),
    ),
    "valor_do_percentual": Acao(
        lambda c: numeros.valor_do_percentual(_bruto(c), _bruto(c, "parametro"), _casas(c)),
        ("entrada", "parametro", "casas"),
    ),
    "aplicar_percentual": Acao(
        lambda c: numeros.aplicar_percentual(_bruto(c), _bruto(c, "parametro"), _casas(c)),
        ("entrada", "parametro", "casas"),
    ),
    "variacao_percentual": Acao(
        lambda c: numeros.variacao_percentual(_bruto(c), _bruto(c, "parametro"), _casas(c)),
        ("entrada", "parametro", "casas"),
    ),
    "ratear": Acao(
        lambda c: numeros.ratear(_bruto(c), _partes(c), _casas(c)),
        ("entrada", "parametro", "casas"),
    ),
    "juros_simples": Acao(
        lambda c: numeros.juros_simples(
            _bruto(c), _bruto(c, "parametro"), _int(c, "parametro2"), _casas(c)
        ),
        ("entrada", "parametro", "parametro2", "casas"),
    ),
    "juros_compostos": Acao(
        lambda c: numeros.juros_compostos(
            _bruto(c), _bruto(c, "parametro"), _int(c, "parametro2"), _casas(c)
        ),
        ("entrada", "parametro", "parametro2", "casas"),
    ),
    "valor_parcela": Acao(
        lambda c: numeros.valor_parcela(
            _bruto(c), _bruto(c, "parametro") or 0, _int(c, "parametro2"), _casas(c)
        ),
        ("entrada", "parametro", "parametro2", "casas"),
    ),
    "somar": Acao(lambda c: numeros.somar(_lista(c), _casas(c)), _NC),
    "media": Acao(lambda c: numeros.media(_lista(c), _casas(c)), _NC),
    "mediana": Acao(lambda c: numeros.mediana(_lista(c), _casas(c)), _NC),
    "maior_e_menor": Acao(
        lambda c: dict(zip(("maior", "menor"), numeros.maior_e_menor(_lista(c)), strict=True)), _N
    ),
    "por_extenso": Acao(lambda c: numeros.numero_por_extenso(_int(c, "entrada")), _N),
    "valor_por_extenso": Acao(lambda c: numeros.valor_por_extenso(_bruto(c)), _N),
}


def _partes(c: Config) -> int | list[Any]:
    valor = _json(c, "parametro")
    if isinstance(valor, list):
        return valor
    return _int(c, "parametro")


# --------------------------------------------------------- variáveis
_V = ("entrada",)
_VC = ("entrada", "campo")
_VP = ("entrada", "parametro")
_ACOES_VARIAVEIS: dict[str, Acao] = {
    "esta_vazio": Acao(lambda c: variaveis.esta_vazio(_json(c)), _V),
    "valor_ou_padrao": Acao(
        lambda c: variaveis.valor_ou_padrao(_json(c), _json(c, "parametro")), _VP
    ),
    "para_texto": Acao(lambda c: variaveis.para_texto(_json(c)), _V),
    "para_inteiro": Acao(lambda c: variaveis.para_inteiro(_bruto(c), None), _V),
    "para_decimal": Acao(lambda c: variaveis.para_decimal(_bruto(c), None), _V),
    "para_booleano": Acao(lambda c: variaveis.para_booleano(_bruto(c), None), _V),
    "para_lista": Acao(lambda c: variaveis.para_lista(_json(c), c.get("parametro") or ","), _VP),
    "ler_json": Acao(lambda c: variaveis.ler_json(_bruto(c), None), _V),
    "para_json": Acao(lambda c: variaveis.para_json(_json(c)), _V),
    "tipo_da_variavel": Acao(lambda c: variaveis.tipo_da_variavel(_json(c)), _V),
    "obter_valor": Acao(
        lambda c: variaveis.obter_valor(_json(c), _campo(c), _json(c, "parametro")),
        ("entrada", "campo", "parametro"),
    ),
    "definir_valor": Acao(
        lambda c: variaveis.definir_valor(_dict(c), _campo(c), _json(c, "parametro")),
        ("entrada", "campo", "parametro"),
    ),
    "achatar_dicionario": Acao(lambda c: variaveis.achatar_dicionario(_dict(c)), _V),
    "desachatar_dicionario": Acao(lambda c: variaveis.desachatar_dicionario(_dict(c)), _V),
    "mesclar_dicionarios": Acao(
        lambda c: variaveis.mesclar_dicionarios(_dict(c), _dict(c, "parametro")), _VP
    ),
    "filtrar_chaves": Acao(
        lambda c: variaveis.filtrar_chaves(_dict(c), _lista(c, "parametro")), _VP
    ),
    "remover_chaves": Acao(
        lambda c: variaveis.remover_chaves(_dict(c), _lista(c, "parametro")), _VP
    ),
    "renomear_chaves": Acao(
        lambda c: variaveis.renomear_chaves(_dict(c), _dict(c, "parametro")), _VP
    ),
    "remover_vazios": Acao(lambda c: variaveis.remover_vazios(_json(c)), _V),
    "inverter_dicionario": Acao(lambda c: variaveis.inverter_dicionario(_dict(c)), _V),
    "comparar_dicionarios": Acao(
        lambda c: variaveis.comparar_dicionarios(_dict(c), _dict(c, "parametro")), _VP
    ),
    "dividir_em_lotes": Acao(
        lambda c: variaveis.dividir_em_lotes(_lista(c), _int(c, "parametro")), _VP
    ),
    "remover_duplicados": Acao(
        lambda c: variaveis.remover_duplicados(_lista(c), c.get("campo") or None), _VC
    ),
    "achatar_lista": Acao(lambda c: variaveis.achatar_lista(_lista(c)), _V),
    "agrupar_por": Acao(lambda c: variaveis.agrupar_por(_lista(c), _campo(c)), _VC),
    "ordenar_por": Acao(
        lambda c: variaveis.ordenar_por(
            _lista(c), _campo(c), variaveis.para_booleano(c.get("parametro"))
        ),
        ("entrada", "campo", "parametro"),
    ),
    "filtrar_por": Acao(lambda c: variaveis.filtrar_por(_lista(c), **_dict(c, "parametro")), _VP),
    "contar_ocorrencias": Acao(
        lambda c: variaveis.contar_ocorrencias(_lista(c), c.get("campo") or None), _VC
    ),
    "somar_campo": Acao(lambda c: variaveis.somar_campo(_lista(c), _campo(c)), _VC),
    "extrair_campo": Acao(lambda c: variaveis.extrair_campo(_lista(c), _campo(c)), _VC),
    "diferenca_listas": Acao(
        lambda c: variaveis.diferenca_listas(_lista(c), _lista(c, "parametro")), _VP
    ),
    "intersecao_listas": Acao(
        lambda c: variaveis.intersecao_listas(_lista(c), _lista(c, "parametro")), _VP
    ),
    "primeiro": Acao(lambda c: variaveis.primeiro(_lista(c), None, **_dict(c, "parametro")), _VP),
    "ultimo": Acao(lambda c: variaveis.ultimo(_lista(c)), _V),
    "zipar_para_dicionarios": Acao(
        lambda c: variaveis.zipar_para_dicionarios(_lista(c), _lista(c, "parametro")), _VP
    ),
}


def _campo(c: Config) -> str:
    campo = str(c.get("campo") or "").strip()
    if not campo:
        raise ValueError("Informe o campo/caminho (ex.: cliente.nome ou itens[0].preco).")
    return campo


# -------------------------------------------------------------- texto
_T = ("entrada",)
_TP = ("entrada", "parametro")
_ACOES_TEXTO: dict[str, Acao] = {
    "extrair_cpfs": Acao(lambda c: texto.extrair_cpfs(_texto(c)), _T),
    "extrair_cnpjs": Acao(lambda c: texto.extrair_cnpjs(_texto(c)), _T),
    "extrair_ceps": Acao(lambda c: texto.extrair_ceps(_texto(c)), _T),
    "extrair_telefones": Acao(lambda c: texto.extrair_telefones(_texto(c)), _T),
    "extrair_emails": Acao(lambda c: texto.extrair_emails(_texto(c)), _T),
    "extrair_urls": Acao(lambda c: texto.extrair_urls(_texto(c)), _T),
    "extrair_datas": Acao(lambda c: texto.extrair_datas(_texto(c)), _T),
    "extrair_valores_monetarios": Acao(lambda c: texto.extrair_valores_monetarios(_texto(c)), _T),
    "extrair_numeros": Acao(lambda c: texto.extrair_numeros(_texto(c)), _T),
    "extrair_entre": Acao(
        lambda c: texto.extrair_entre(_texto(c), _texto(c, "parametro"), _texto(c, "parametro2")),
        ("entrada", "parametro", "parametro2"),
    ),
    "extrair_entre_todos": Acao(
        lambda c: texto.extrair_entre(
            _texto(c), _texto(c, "parametro"), _texto(c, "parametro2"), todos=True
        ),
        ("entrada", "parametro", "parametro2"),
    ),
    "extrair_apos": Acao(lambda c: texto.extrair_apos(_texto(c), _texto(c, "parametro")), _TP),
    "remover_html": Acao(lambda c: texto.remover_html(_texto(c)), _T),
    "remover_caracteres_especiais": Acao(
        lambda c: texto.remover_caracteres_especiais(_texto(c)), _T
    ),
    "apenas_letras": Acao(lambda c: texto.apenas_letras(_texto(c)), _T),
    "normalizar_espacos": Acao(lambda c: texto.normalizar_espacos(_texto(c)), _T),
    "preencher_esquerda": Acao(
        lambda c: texto.preencher_esquerda(
            _texto(c), _int(c, "parametro"), _texto(c, "parametro2") or "0"
        ),
        ("entrada", "parametro", "parametro2"),
    ),
    "preencher_direita": Acao(
        lambda c: texto.preencher_direita(
            _texto(c), _int(c, "parametro"), _texto(c, "parametro2") or " "
        ),
        ("entrada", "parametro", "parametro2"),
    ),
    "campo_posicional_texto": Acao(
        lambda c: texto.campo_posicional(_texto(c), _int(c, "parametro")), _TP
    ),
    "campo_posicional_numero": Acao(
        lambda c: texto.campo_posicional(_texto(c), _int(c, "parametro"), True), _TP
    ),
    "para_snake_case": Acao(lambda c: texto.para_snake_case(_texto(c)), _T),
    "para_camel_case": Acao(lambda c: texto.para_camel_case(_texto(c)), _T),
    "capitalizar_nome": Acao(lambda c: texto.capitalizar_nome(_texto(c)), _T),
    "iniciais": Acao(lambda c: texto.iniciais(_texto(c)), _T),
    "contar_ocorrencias": Acao(
        lambda c: texto.contar_ocorrencias(_texto(c), _texto(c, "parametro")), _TP
    ),
    "contar_palavras": Acao(lambda c: texto.contar_palavras(_texto(c)), _T),
    "contem_algum": Acao(
        lambda c: texto.contem_algum(_texto(c), [str(t) for t in _lista(c, "parametro")]), _TP
    ),
    "similaridade": Acao(lambda c: texto.similaridade(_texto(c), _texto(c, "parametro")), _TP),
    "quebrar_linhas": Acao(
        lambda c: texto.quebrar_linhas(_texto(c), _int(c, "parametro", 80)), _TP
    ),
    "mascarar_texto": Acao(lambda c: texto.mascarar_texto(_texto(c), _int(c, "parametro", 4)), _TP),
    "mascarar_documento": Acao(lambda c: texto.mascarar_documento(_texto(c)), _T),
    "mascarar_email": Acao(lambda c: texto.mascarar_email(_texto(c)), _T),
}


# --------------------------------------------------------- documentos
_B = ("entrada",)
_ACOES_DOCUMENTOS: dict[str, Acao] = {
    "cpf_validar": Acao(lambda c: validacao.validar_cpf(_texto(c)), _B),
    "cpf_formatar": Acao(lambda c: validacao.formatar_cpf(_texto(c)), _B),
    "cpf_gerar": Acao(lambda c: validacao.gerar_cpf(), ()),
    "cnpj_validar": Acao(lambda c: validacao.validar_cnpj(_texto(c)), _B),
    "cnpj_formatar": Acao(lambda c: validacao.formatar_cnpj(_texto(c)), _B),
    "cnpj_gerar": Acao(lambda c: validacao.gerar_cnpj(), ()),
    "cpf_ou_cnpj_validar": Acao(lambda c: validacao.validar_cpf_ou_cnpj(_texto(c)), _B),
    "cpf_ou_cnpj_formatar": Acao(lambda c: validacao.formatar_documento(_texto(c)), _B),
    "cep_validar": Acao(lambda c: validacao.validar_cep(_texto(c)), _B),
    "telefone_validar": Acao(lambda c: validacao.validar_telefone_br(_texto(c)), _B),
    "email_validar": Acao(lambda c: validacao.validar_email(_texto(c)), _B),
    "pis_validar": Acao(lambda c: validacao.validar_pis(_texto(c)), _B),
    "pis_formatar": Acao(lambda c: validacao.formatar_pis(_texto(c)), _B),
    "placa_validar": Acao(lambda c: validacao.validar_placa(_texto(c)), _B),
    "placa_formatar": Acao(lambda c: validacao.formatar_placa(_texto(c)), _B),
    "placa_para_mercosul": Acao(lambda c: validacao.placa_para_mercosul(_texto(c)), _B),
    "renavam_validar": Acao(lambda c: validacao.validar_renavam(_texto(c)), _B),
    "cartao_validar": Acao(lambda c: validacao.validar_cartao_credito(_texto(c)), _B),
    "cartao_bandeira": Acao(lambda c: validacao.bandeira_cartao(_texto(c)), _B),
    "chave_nfe_validar": Acao(lambda c: validacao.validar_chave_nfe(_texto(c)), _B),
    "chave_nfe_dados": Acao(lambda c: validacao.dados_chave_nfe(_texto(c)), _B),
    "chave_nfe_formatar": Acao(lambda c: validacao.formatar_chave_nfe(_texto(c)), _B),
    "boleto_validar": Acao(lambda c: validacao.validar_boleto(_texto(c)), _B),
    "boleto_dados": Acao(lambda c: validacao.dados_boleto(_texto(c)), _B),
    "pix_tipo_chave": Acao(lambda c: validacao.tipo_chave_pix(_texto(c)), _B),
    "url_validar": Acao(lambda c: validacao.validar_url(_texto(c)), _B),
    "uuid_validar": Acao(lambda c: validacao.validar_uuid(_texto(c)), _B),
    "uf_por_codigo_ibge": Acao(lambda c: validacao.uf_por_codigo_ibge(_texto(c)), _B),
    "idade": Acao(lambda c: validacao.idade(_texto(c)), _B),
}


# ------------------------------------------------------------- fiscal
def _xml(c: Config) -> str | bytes:
    """XML da nota: texto (``<...``) ou base64 (ex.: anexo de e-mail)."""
    import base64
    import binascii

    valor = _texto(c).strip()
    if not valor:
        raise ValueError("Informe o XML da nota (texto ou base64) na entrada.")
    if valor.startswith("<"):
        return valor
    try:
        return base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("A entrada não é XML nem base64 de um XML.") from exc


def _itens_da_nota(c: Config) -> list[dict[str, Any]]:
    nota = fiscal.ler_nota(_xml(c))
    emitente = (nota.get("emitente") or nota.get("prestador") or {}).get("nome", "")
    return [
        {**item, "numero": nota["numero"], "emitente": emitente, "chave": nota["chave"]}
        for item in nota.get("itens") or []
    ]


def _linha_da_nota(c: Config) -> dict[str, Any]:
    """Uma linha pronta para planilha: campo sem valor vira célula vazia (não ``None``)."""
    linha = fiscal._linha_nota(fiscal.ler_nota(_xml(c)))
    return {campo: "" if valor is None else valor for campo, valor in linha.items()}


_F = ("entrada",)
_ACOES_FISCAL: dict[str, Acao] = {
    "cnpj_consultar": Acao(lambda c: fiscal.consultar_cnpj(_texto(c)), _F),
    "cep_consultar": Acao(lambda c: fiscal.consultar_cep(_texto(c)), _F),
    "nota_ler": Acao(lambda c: fiscal.ler_nota(_xml(c)), _F),
    "nota_linha": Acao(_linha_da_nota, _F),
    "nota_itens": Acao(_itens_da_nota, _F),
}


# ---------------------------------------------------------- catálogo
_ROTULOS = {
    "entrada": ("Entrada", "textarea", "Valor, texto, data ou JSON — aceita {{ ultimo.json }}."),
    "parametro": ("Parâmetro", "text", ""),
    "parametro2": ("Parâmetro 2", "text", ""),
    "campo": ("Campo / caminho", "text", "Ex.: cliente.nome, itens[0].preco"),
    "casas": ("Casas decimais", "number", ""),
    "formato": ("Formato", "text", "Ex.: %d/%m/%Y %H:%M"),
    "feriados_extras": (
        "Feriados locais",
        "text",
        "Datas separadas por vírgula (ex.: 20/01/2026, 25/01/2026).",
    ),
}
_DICAS_PARAMETRO = {
    "capivara_datas": "Quantidade (dias/meses…), data final, ou N do enésimo dia útil.",
    "capivara_numeros": "Total, percentual, taxa %, partes/pesos do rateio ([1,2,3]) ou mínimo.",
    "capivara_variaveis": "Padrão, separador, 2º objeto/lista, tamanho do lote ou condições JSON.",
    "capivara_texto": "Marcador inicial, tamanho, trecho a contar ou termos (lista).",
}


def _campos(tipo: str, acoes: dict[str, Acao], padrao: str) -> list[dict[str, Any]]:
    campos: list[dict[str, Any]] = [
        {
            "nome": "acao",
            "rotulo": "Ação",
            "tipo": "select",
            "placeholder": "",
            "ajuda": "",
            "opcoes": list(acoes),
            "padrao": padrao,
            "obrigatorio": False,
        }
    ]
    for nome, (rotulo, tipo_campo, ajuda) in _ROTULOS.items():
        usam = [acao for acao, spec in acoes.items() if nome in spec.campos]
        if not usam:
            continue
        if nome == "parametro":
            ajuda = _DICAS_PARAMETRO.get(tipo, ajuda)
        campos.append(
            {
                "nome": nome,
                "rotulo": rotulo,
                "tipo": tipo_campo,
                "placeholder": "",
                "ajuda": ajuda,
                "opcoes": [],
                "padrao": 2 if nome == "casas" else "",
                "obrigatorio": False,
                "mostrar_se": {"acao": usam},
            }
        )
    return campos


_NOS: dict[str, tuple[str, str, str, str, dict[str, Acao], str]] = {
    "capivara_datas": (
        "Datas",
        "📅",
        "#2D7FF9",
        "Somar, comparar e formatar datas; dias úteis, feriados e competência.",
        _ACOES_DATAS,
        "hoje",
    ),
    "capivara_numeros": (
        "Números",
        "🔢",
        "#0F9D58",
        "Converter R$ 1.234,56, formatar, percentuais, rateio, juros e valor por extenso.",
        _ACOES_NUMEROS,
        "converter",
    ),
    "capivara_variaveis": (
        "Variáveis e listas",
        "🧮",
        "#7B61FF",
        "Padrões, conversões seguras, caminhos em JSON, dicionários e listas de registros.",
        _ACOES_VARIAVEIS,
        "obter_valor",
    ),
    "capivara_texto": (
        "Texto: extrair e formatar",
        "🔎",
        "#F29900",
        "Extrair CPF/CNPJ/CEP/datas/valores, trechos entre marcadores, máscaras e formatos.",
        _ACOES_TEXTO,
        "extrair_entre",
    ),
    "capivara_documentos": (
        "Documentos BR",
        "🪪",
        "#009C3B",
        "CPF, CNPJ, PIS, placa, RENAVAM, cartão, chave NF-e, boleto e chave Pix.",
        _ACOES_DOCUMENTOS,
        "cpf_validar",
    ),
    "capivara_fiscal": (
        "Fiscal: CNPJ, CEP e notas",
        "🧾",
        "#B45309",
        "Consultar CNPJ na Receita e CEP; ler XML de NF-e, NFC-e e NFS-e (linha pronta"
        " para planilha e itens da nota).",
        _ACOES_FISCAL,
        "cnpj_consultar",
    ),
}

CONECTORES: list[dict[str, Any]] = [
    {
        "tipo": tipo,
        "nome": nome,
        "categoria": "Funções Capivara",
        "conjunto": "Funções Capivara",
        "icone": icone,
        "cor": cor,
        "descricao": descricao,
        "docs": "",
        "entradas": 1,
        "saidas": 1,
        "campos": _campos(tipo, acoes, padrao),
    }
    for tipo, (nome, icone, cor, descricao, acoes, padrao) in _NOS.items()
]
TIPOS = set(_NOS)


# ---------------------------------------------------------- execução
def _serializar(valor: Any) -> Any:
    if isinstance(valor, datetime):
        return valor.isoformat(timespec="seconds")
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, dict):
        return {
            str(k)
            if not isinstance(k, (str, int, float, bool)) and k is not None
            else k: _serializar(v)
            for k, v in valor.items()
        }
    if isinstance(valor, (list, tuple, set, frozenset)):
        itens = sorted(valor) if isinstance(valor, (set, frozenset)) else valor
        return [_serializar(v) for v in itens]
    return valor


def executar_funcao(tipo: str, config: Config) -> dict[str, Any]:
    """Executa a ação do nó e devolve ``{'acao', 'resultado'}`` (+ ``resultado_br`` para datas)."""
    _, _, _, _, acoes, padrao = _NOS[tipo]
    acao = str(config.get("acao") or padrao)
    if acao not in acoes:
        raise ValueError(f"Ação desconhecida em {_NOS[tipo][0]}: {acao}")
    bruto = acoes[acao].executar(config)
    saida: dict[str, Any] = {"acao": acao, "resultado": _serializar(bruto)}
    if isinstance(bruto, datetime):
        saida["resultado_br"] = bruto.strftime("%d/%m/%Y %H:%M:%S")
    elif isinstance(bruto, date):
        saida["resultado_br"] = bruto.strftime("%d/%m/%Y")
    return saida
