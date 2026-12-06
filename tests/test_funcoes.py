"""Nós de Funções Capivara: todas as ações têm exemplo e rodam."""

from __future__ import annotations

import json

import pytest

from app import funcoes
from app.capivara import fiscal, validacao
from app.connectors import CATALOGO_POR_TIPO, executar

PEDIDOS = json.dumps(
    [
        {"id": 1, "uf": "SP", "valor": "10,50"},
        {"id": 2, "uf": "RJ", "valor": 5},
        {"id": 3, "uf": "SP", "valor": None},
    ]
)
CPF = "529.982.247-25"


def _chave_nfe() -> str:
    sem_dv = "35" + "2612" + "12345678000190" + "55" + "001" + "000012345" + "1" + "87654321"
    soma = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(sem_dv)))
    resto = soma % 11
    return sem_dv + str(0 if resto < 2 else 11 - resto)


def _boleto() -> str:
    sem_dv = "341" + "9" + "1234" + "0000012345" + "1" * 25
    total = sum(int(c) * (2 + i % 8) for i, c in enumerate(reversed(sem_dv)))
    dv = 11 - total % 11
    return sem_dv[:4] + str(1 if dv in (0, 10, 11) else dv) + sem_dv[4:]


NFE = """<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe>
<infNFe Id="NFe35261111222333000181550010000012341000012345">
<ide><mod>55</mod><serie>1</serie><nNF>1234</nNF><dhEmi>2026-11-03T10:15:00-03:00</dhEmi><tpNF>1</tpNF></ide>
<emit><CNPJ>11222333000181</CNPJ><xNome>Capivara Comércio Ltda</xNome></emit>
<dest><CPF>52998224725</CPF><xNome>Ana Souza</xNome></dest>
<det nItem="1"><prod><cProd>P1</cProd><xProd>Caneca</xProd><NCM>69120000</NCM><CFOP>5102</CFOP>
<qCom>2</qCom><vUnCom>25</vUnCom><vProd>50.00</vProd></prod><imposto/></det>
<total><ICMSTot><vProd>50.00</vProd><vNF>50.00</vNF></ICMSTot></total>
</infNFe></NFe><protNFe><infProt><cStat>100</cStat><nProt>1</nProt></infProt></protNFe></nfeProc>"""

NFSE = """<CompNfse><Nfse><InfNfse><Numero>88</Numero><DataEmissao>2026-10-01T10:00:00</DataEmissao>
<Servico><Valores><ValorServicos>200.00</ValorServicos><ValorIss>4.00</ValorIss></Valores>
<Discriminacao>Licença</Discriminacao></Servico>
<PrestadorServico><RazaoSocial>Capivara Serviços</RazaoSocial></PrestadorServico>
</InfNfse></Nfse></CompNfse>"""

_RESPOSTAS_API = {
    "cnpj/v1/11222333000181": {
        "cnpj": "11222333000181",
        "razao_social": "CAPIVARA COMERCIO LTDA",
        "descricao_situacao_cadastral": "ATIVA",
        "cep": "01310100",
    },
    "viacep.com.br/ws/01310100": {
        "cep": "01310-100",
        "logradouro": "Avenida Paulista",
        "localidade": "São Paulo",
        "uf": "SP",
    },
}


@pytest.fixture(autouse=True)
def _apis_publicas_falsas(monkeypatch):
    """CNPJ/CEP sem rede: devolve a resposta conforme o trecho da URL."""

    def falso(url, timeout):
        for trecho, resposta in _RESPOSTAS_API.items():
            if trecho in url:
                return resposta
        raise fiscal._NaoEncontrado(url)

    monkeypatch.setattr(fiscal, "_get_json", falso)


# (config, resultado esperado — ``...`` = só precisa rodar)
EXEMPLOS: dict[str, dict[str, tuple[dict, object]]] = {
    "capivara_datas": {
        "hoje": ({}, ...),
        "agora": ({}, ...),
        "formatar": ({"entrada": "2026-12-03", "formato": "%d/%m"}, "03/12"),
        "converter_para_iso": ({"entrada": "03/12/2026"}, "2026-12-03"),
        "por_extenso": ({"entrada": "2026-12-03"}, "3 de dezembro de 2026"),
        "por_extenso_com_dia_semana": (
            {"entrada": "2026-12-03"},
            "quinta-feira, 3 de dezembro de 2026",
        ),
        "nome_dia_semana": ({"entrada": "03/12/2026"}, "quinta-feira"),
        "nome_mes": ({"entrada": "3"}, "março"),
        "competencia": ({"entrada": "03/12/2026"}, "12/2026"),
        "competencia_anterior": ({"entrada": "03/01/2027"}, "12/2026"),
        "timestamp": ({"entrada": "2026-12-03"}, ...),
        "adicionar_dias": ({"entrada": "31/12/2026", "parametro": "1"}, "2027-01-01"),
        "adicionar_semanas": ({"entrada": "01/12/2026", "parametro": "1"}, "2026-12-08"),
        "adicionar_meses": ({"entrada": "31/01/2026", "parametro": "1"}, "2026-02-28"),
        "adicionar_anos": ({"entrada": "29/02/2028", "parametro": "1"}, "2029-02-28"),
        "adicionar_horas": (
            {"entrada": "2026-12-03 23:00", "parametro": "2"},
            "2026-12-04T01:00:00",
        ),
        "adicionar_minutos": (
            {"entrada": "2026-12-03 10:00", "parametro": "30"},
            "2026-12-03T10:30:00",
        ),
        "diferenca_em_dias": ({"entrada": "01/12/2026", "parametro": "03/12/2026"}, 2),
        "diferenca_em_meses": ({"entrada": "15/01/2026", "parametro": "15/03/2026"}, 2),
        "diferenca_em_horas": (
            {"entrada": "2026-12-03 08:00", "parametro": "2026-12-03 09:30"},
            1.5,
        ),
        "esta_entre": (
            {"entrada": "03/12/2026", "parametro": "01/12/2026", "parametro2": "31/12/2026"},
            True,
        ),
        "venceu": ({"entrada": "01/01/2000"}, True),
        "dias_para_vencer": ({"entrada": "01/01/2000"}, ...),
        "primeiro_dia_do_mes": ({"entrada": "15/02/2028"}, "2028-02-01"),
        "ultimo_dia_do_mes": ({"entrada": "15/02/2028"}, "2028-02-29"),
        "inicio_da_semana": ({"entrada": "03/12/2026"}, "2026-11-30"),
        "fim_da_semana": ({"entrada": "03/12/2026"}, "2026-12-06"),
        "trimestre": ({"entrada": "03/12/2026"}, 4),
        "semana_do_ano": ({"entrada": "03/12/2026"}, 49),
        "intervalo_de_datas": (
            {"entrada": "01/12/2026", "parametro": "03/12/2026"},
            ["2026-12-01", "2026-12-02", "2026-12-03"],
        ),
        "e_feriado": ({"entrada": "20/01/2026", "feriados_extras": "20/01/2026"}, True),
        "e_dia_util": ({"entrada": "25/12/2026"}, False),
        "e_fim_de_semana": ({"entrada": "05/12/2026"}, True),
        "feriados_do_ano": ({"entrada": "2026"}, ...),
        "somar_dias_uteis": ({"entrada": "24/12/2026", "parametro": "1"}, "2026-12-28"),
        "contar_dias_uteis": ({"entrada": "01/12/2026", "parametro": "31/12/2026"}, 22),
        "proximo_dia_util": ({"entrada": "31/12/2026"}, "2027-01-04"),
        "proximo_dia_util_incluindo_hoje": ({"entrada": "03/12/2026"}, "2026-12-03"),
        "dia_util_anterior": ({"entrada": "04/01/2027"}, "2026-12-31"),
        "primeiro_dia_util_do_mes": ({"entrada": "15/01/2027"}, "2027-01-04"),
        "ultimo_dia_util_do_mes": ({"entrada": "01/10/2026"}, "2026-10-30"),
        "enesimo_dia_util_do_mes": ({"entrada": "15/12/2026", "parametro": "5"}, "2026-12-07"),
        "duracao_legivel": ({"entrada": "3723"}, "1h 02min 03s"),
    },
    "capivara_numeros": {
        "converter": ({"entrada": "R$ 1.234,56"}, 1234.56),
        "converter_inteiro": ({"entrada": "1.234,99"}, 1234),
        "e_numero": ({"entrada": "abc"}, False),
        "formatar": ({"entrada": "1234.5", "casas": 2}, "1.234,50"),
        "formatar_moeda": ({"entrada": -1234.5}, "-R$ 1.234,50"),
        "formatar_percentual": ({"entrada": 0.1234}, "12,34%"),
        "formatar_percentual_ja_em_porcentagem": ({"entrada": 12.5, "casas": 1}, "12,5%"),
        "formatar_bytes": ({"entrada": 1536}, "1,5 KB"),
        "formatar_compacto": ({"entrada": 1500}, "1,5 mil"),
        "preencher_zeros": ({"entrada": "42", "parametro": "5"}, "00042"),
        "arredondar": ({"entrada": 2.345}, 2.35),
        "arredondar_bancario": ({"entrada": 2.345}, 2.34),
        "truncar": ({"entrada": 2.349}, 2.34),
        "limitar": ({"entrada": 150, "parametro": 0, "parametro2": 100}, 100),
        "calcular_percentual": ({"entrada": 25, "parametro": 200}, 12.5),
        "valor_do_percentual": ({"entrada": 250, "parametro": 10}, 25.0),
        "aplicar_percentual": ({"entrada": 100, "parametro": -15}, 85.0),
        "variacao_percentual": ({"entrada": 100, "parametro": 120}, 20.0),
        "ratear": ({"entrada": "R$ 100,00", "parametro": "3"}, [33.34, 33.33, 33.33]),
        "juros_simples": ({"entrada": 1000, "parametro": 1, "parametro2": 12}, 1120.0),
        "juros_compostos": ({"entrada": 1000, "parametro": 1, "parametro2": 12}, 1126.83),
        "valor_parcela": ({"entrada": 1000, "parametro": 2, "parametro2": 12}, 94.56),
        "somar": ({"entrada": '["1.234,56", 10, "R$ 0,44"]'}, 1245.0),
        "media": ({"entrada": "[1, 2, 3]"}, 2.0),
        "mediana": ({"entrada": "1, 9, 3"}, 3.0),
        "maior_e_menor": ({"entrada": "[10, 3, 7]"}, {"maior": 10.0, "menor": 3.0}),
        "por_extenso": ({"entrada": "1234"}, "mil duzentos e trinta e quatro"),
        "valor_por_extenso": ({"entrada": "1,50"}, "um real e cinquenta centavos"),
    },
    "capivara_variaveis": {
        "esta_vazio": ({"entrada": "  "}, True),
        "valor_ou_padrao": ({"entrada": "", "parametro": "N/D"}, "N/D"),
        "para_texto": ({"entrada": 10.0}, "10"),
        "para_inteiro": ({"entrada": "1.234"}, 1234),
        "para_decimal": ({"entrada": "R$ 1,50"}, 1.5),
        "para_booleano": ({"entrada": "Sim"}, True),
        "para_lista": ({"entrada": "a; b", "parametro": ";"}, ["a", "b"]),
        "ler_json": ({"entrada": '{"a": 1}'}, {"a": 1}),
        "para_json": ({"entrada": {"a": 1}}, '{\n  "a": 1\n}'),
        "tipo_da_variavel": ({"entrada": "[1]"}, "lista"),
        "obter_valor": ({"entrada": '{"a": {"b": [{"c": 7}]}}', "campo": "a.b[0].c"}, 7),
        "definir_valor": ({"entrada": "{}", "campo": "a.b", "parametro": "1"}, {"a": {"b": 1}}),
        "achatar_dicionario": ({"entrada": '{"a": {"b": 1}}'}, {"a.b": 1}),
        "desachatar_dicionario": ({"entrada": '{"a.b": 1}'}, {"a": {"b": 1}}),
        "mesclar_dicionarios": (
            {"entrada": '{"a": {"b": 1}}', "parametro": '{"a": {"c": 2}}'},
            {"a": {"b": 1, "c": 2}},
        ),
        "filtrar_chaves": ({"entrada": '{"a": 1, "b": 2}', "parametro": "b"}, {"b": 2}),
        "remover_chaves": ({"entrada": '{"a": 1, "b": 2}', "parametro": '["a"]'}, {"b": 2}),
        "renomear_chaves": ({"entrada": '{"a": 1}', "parametro": '{"a": "z"}'}, {"z": 1}),
        "remover_vazios": ({"entrada": '{"a": 1, "b": null, "c": ""}'}, {"a": 1}),
        "inverter_dicionario": ({"entrada": '{"a": "x"}'}, {"x": "a"}),
        "comparar_dicionarios": (
            {"entrada": '{"a": 1}', "parametro": '{"a": 2}'},
            {"adicionados": {}, "removidos": {}, "alterados": {"a": [1, 2]}},
        ),
        "dividir_em_lotes": ({"entrada": "[1, 2, 3]", "parametro": "2"}, [[1, 2], [3]]),
        "remover_duplicados": ({"entrada": PEDIDOS, "campo": "uf"}, ...),
        "achatar_lista": ({"entrada": "[1, [2, [3]]]"}, [1, 2, 3]),
        "agrupar_por": ({"entrada": PEDIDOS, "campo": "uf"}, ...),
        "ordenar_por": ({"entrada": PEDIDOS, "campo": "valor", "parametro": "sim"}, ...),
        "filtrar_por": (
            {"entrada": PEDIDOS, "parametro": '{"uf": "RJ"}'},
            [{"id": 2, "uf": "RJ", "valor": 5}],
        ),
        "contar_ocorrencias": ({"entrada": PEDIDOS, "campo": "uf"}, {"SP": 2, "RJ": 1}),
        "somar_campo": ({"entrada": PEDIDOS, "campo": "valor"}, 15.5),
        "extrair_campo": ({"entrada": PEDIDOS, "campo": "id"}, [1, 2, 3]),
        "diferenca_listas": ({"entrada": "[1, 2, 3]", "parametro": "[2]"}, [1, 3]),
        "intersecao_listas": ({"entrada": "[1, 2, 3]", "parametro": "[2, 3, 4]"}, [2, 3]),
        "primeiro": (
            {"entrada": PEDIDOS, "parametro": '{"uf": "SP"}'},
            {"id": 1, "uf": "SP", "valor": "10,50"},
        ),
        "ultimo": ({"entrada": "[1, 2]"}, 2),
        "zipar_para_dicionarios": (
            {"entrada": '["nome"]', "parametro": '[["Ana"]]'},
            [{"nome": "Ana"}],
        ),
    },
    "capivara_texto": {
        "extrair_cpfs": ({"entrada": "CPF 123.456.789-09"}, ["12345678909"]),
        "extrair_cnpjs": ({"entrada": "CNPJ 12.345.678/0001-90"}, ["12345678000190"]),
        "extrair_ceps": ({"entrada": "CEP 01310-100"}, ["01310100"]),
        "extrair_telefones": ({"entrada": "tel (11) 98765-4321"}, ["11987654321"]),
        "extrair_emails": ({"entrada": "a@b.com"}, ["a@b.com"]),
        "extrair_urls": ({"entrada": "ver https://a.com/x"}, ["https://a.com/x"]),
        "extrair_datas": ({"entrada": "em 03/12/2026"}, ["03/12/2026"]),
        "extrair_valores_monetarios": ({"entrada": "R$ 1.234,56"}, [1234.56]),
        "extrair_numeros": ({"entrada": "a1b22"}, ...),
        "extrair_entre": (
            {"entrada": "Pedido: 123;", "parametro": "Pedido:", "parametro2": ";"},
            "123",
        ),
        "extrair_entre_todos": (
            {"entrada": "[a][b]", "parametro": "[", "parametro2": "]"},
            ["a", "b"],
        ),
        "extrair_apos": ({"entrada": "Nome: ACME\nX", "parametro": "Nome:"}, "ACME"),
        "remover_html": ({"entrada": "<b>a &amp; b</b>"}, "a & b"),
        "remover_caracteres_especiais": ({"entrada": "a#b!"}, "ab"),
        "apenas_letras": ({"entrada": "R2D2"}, "RD"),
        "normalizar_espacos": ({"entrada": " a   b "}, "a b"),
        "preencher_esquerda": ({"entrada": "42", "parametro": "5"}, "00042"),
        "preencher_direita": ({"entrada": "AB", "parametro": "4", "parametro2": "."}, "AB.."),
        "campo_posicional_texto": ({"entrada": "João", "parametro": "6"}, "JOAO  "),
        "campo_posicional_numero": ({"entrada": "12,34", "parametro": "6"}, "001234"),
        "para_snake_case": ({"entrada": "Valor Total"}, "valor_total"),
        "para_camel_case": ({"entrada": "valor total"}, "valorTotal"),
        "capitalizar_nome": ({"entrada": "ANA DE SOUZA"}, "Ana de Souza"),
        "iniciais": ({"entrada": "Arthur de Faria Santos"}, "AS"),
        "contar_ocorrencias": ({"entrada": "Banana", "parametro": "an"}, 2),
        "contar_palavras": ({"entrada": "um dois três"}, 3),
        "contem_algum": ({"entrada": "Pagamento APROVADO", "parametro": "aprovado, pago"}, True),
        "similaridade": ({"entrada": "abc", "parametro": "abc"}, 1.0),
        "quebrar_linhas": ({"entrada": "a b c d", "parametro": "3"}, ["a b", "c d"]),
        "mascarar_texto": ({"entrada": "12345678900", "parametro": "4"}, "*******8900"),
        "mascarar_documento": ({"entrada": "12345678909"}, "***.456.789-**"),
        "mascarar_email": ({"entrada": "fulano@x.com"}, ...),
    },
    "capivara_documentos": {
        "cpf_validar": ({"entrada": CPF}, True),
        "cpf_formatar": ({"entrada": "52998224725"}, CPF),
        "cpf_gerar": ({}, ...),
        "cnpj_validar": ({"entrada": "11.222.333/0001-81"}, True),
        "cnpj_formatar": ({"entrada": "11222333000181"}, "11.222.333/0001-81"),
        "cnpj_gerar": ({}, ...),
        "cpf_ou_cnpj_validar": ({"entrada": CPF}, True),
        "cpf_ou_cnpj_formatar": ({"entrada": "11222333000181"}, "11.222.333/0001-81"),
        "cep_validar": ({"entrada": "01310-100"}, True),
        "telefone_validar": ({"entrada": "(11) 98765-4321"}, True),
        "email_validar": ({"entrada": "a@b.com"}, True),
        "pis_validar": ({"entrada": "11111111111"}, False),
        "pis_formatar": ({"entrada": "12345678919"}, "123.45678.91-9"),
        "placa_validar": ({"entrada": "BRA2E19"}, True),
        "placa_formatar": ({"entrada": "abc1234"}, "ABC-1234"),
        "placa_para_mercosul": ({"entrada": "ABC1234"}, "ABC1C34"),
        "renavam_validar": ({"entrada": "00000000000"}, False),
        "cartao_validar": ({"entrada": "4111 1111 1111 1111"}, True),
        "cartao_bandeira": ({"entrada": "4111111111111111"}, "visa"),
        "chave_nfe_validar": ({"entrada": _chave_nfe()}, True),
        "chave_nfe_dados": ({"entrada": _chave_nfe()}, ...),
        "chave_nfe_formatar": ({"entrada": _chave_nfe()}, ...),
        "boleto_validar": ({"entrada": _boleto()}, True),
        "boleto_dados": ({"entrada": _boleto()}, ...),
        "pix_tipo_chave": ({"entrada": "+5511987654321"}, "telefone"),
        "url_validar": ({"entrada": "https://capivara.com"}, True),
        "uuid_validar": ({"entrada": "123"}, False),
        "uf_por_codigo_ibge": ({"entrada": "3550308"}, "SP"),
        "idade": ({"entrada": "01/01/2000"}, ...),
    },
    "capivara_fiscal": {
        "cnpj_consultar": ({"entrada": "11.222.333/0001-81"}, ...),
        "cep_consultar": ({"entrada": "01310-100"}, ...),
        "nota_ler": ({"entrada": NFE}, ...),
        "nota_linha": ({"entrada": NFE}, ...),
        "nota_itens": ({"entrada": NFE}, ...),
    },
}


def _acoes(tipo: str) -> list[str]:
    return next(c for c in CATALOGO_POR_TIPO[tipo]["campos"] if c["nome"] == "acao")["opcoes"]


def test_todo_no_esta_no_catalogo_e_toda_acao_tem_exemplo():
    assert set(EXEMPLOS) == funcoes.TIPOS
    for tipo in funcoes.TIPOS:
        item = CATALOGO_POR_TIPO[tipo]
        assert item["conjunto"] == "Funções Capivara" and item["logo"].endswith(".svg")
        assert set(_acoes(tipo)) == set(EXEMPLOS[tipo]), tipo


@pytest.mark.parametrize(
    "tipo,acao",
    [(tipo, acao) for tipo, acoes in EXEMPLOS.items() for acao in acoes],
)
def test_cada_acao_roda(tipo, acao):
    config, esperado = EXEMPLOS[tipo][acao]
    saida = executar(tipo, {"acao": acao, **config}, {})
    assert saida["acao"] == acao
    json.dumps(saida)  # o resultado precisa ser serializável para o trace
    if esperado is not ...:
        assert saida["resultado"] == esperado


def test_campos_aparecem_so_nas_acoes_que_usam():
    campos = {c["nome"]: c for c in CATALOGO_POR_TIPO["capivara_datas"]["campos"]}
    assert "formatar" in campos["formato"]["mostrar_se"]["acao"]
    assert "hoje" not in campos["entrada"]["mostrar_se"]["acao"]
    assert "feriados_extras" in campos and "campo" not in campos


def test_datas_tem_resultado_br_e_erros_viram_value_error():
    saida = executar(
        "capivara_datas", {"acao": "adicionar_dias", "entrada": "31/12/2026", "parametro": "1"}, {}
    )
    assert saida["resultado_br"] == "01/01/2027"
    with pytest.raises(ValueError, match="Ação desconhecida"):
        executar("capivara_numeros", {"acao": "nada"}, {})
    with pytest.raises(ValueError, match="inteiro"):
        executar("capivara_datas", {"acao": "adicionar_dias", "entrada": "31/12/2026"}, {})
    with pytest.raises(ValueError, match="campo"):
        executar("capivara_variaveis", {"acao": "obter_valor", "entrada": "{}"}, {})
    with pytest.raises(ValueError):
        executar("capivara_datas", {"acao": "formatar", "entrada": "ontem"}, {})


def test_template_do_passo_anterior():
    contexto = {"ultimo": {"json": {"itens": [{"preco": "R$ 1.234,56"}]}}}
    saida = executar(
        "capivara_numeros",
        {"acao": "converter", "entrada": "{{ ultimo.json.itens.0.preco }}"},
        contexto,
    )
    assert saida["resultado"] == 1234.56


def test_copia_das_funcoes_e_identica_ao_validador_do_cpf():
    assert validacao.validar_cpf(CPF) and not validacao.validar_cpf("111.111.111-11")


def test_fiscal_consultas_e_notas():
    empresa = executar(
        "capivara_fiscal", {"acao": "cnpj_consultar", "entrada": "11222333000181"}, {}
    )
    assert empresa["resultado"]["razao_social"] == "CAPIVARA COMERCIO LTDA"
    assert empresa["resultado"]["fonte"] == "BrasilAPI"
    cep = executar("capivara_fiscal", {"acao": "cep_consultar", "entrada": "01310100"}, {})
    assert cep["resultado"]["cidade"] == "São Paulo"
    with pytest.raises(ValueError, match="não encontrado"):
        executar("capivara_fiscal", {"acao": "cep_consultar", "entrada": "99999-999"}, {})
    with pytest.raises(ValueError, match="CNPJ inválido"):
        executar("capivara_fiscal", {"acao": "cnpj_consultar", "entrada": "123"}, {})


def test_fiscal_le_xml_em_texto_ou_base64():
    import base64

    nota = executar("capivara_fiscal", {"acao": "nota_ler", "entrada": NFE}, {})["resultado"]
    assert nota["tipo"] == "NF-e" and nota["autorizada"] and nota["totais"]["valor_nota"] == 50
    em_base64 = base64.b64encode(NFE.encode()).decode()
    linha = executar("capivara_fiscal", {"acao": "nota_linha", "entrada": em_base64}, {})
    assert linha["resultado"]["valor_total"] == 50
    assert linha["resultado"]["emissao"] == "2026-11-03T10:15:00"  # pronto para planilha
    itens = executar("capivara_fiscal", {"acao": "nota_itens", "entrada": NFE}, {})["resultado"]
    assert itens == [
        {
            **itens[0],
            "descricao": "Caneca",
            "quantidade": 2.0,
            "numero": "1234",
            "emitente": "Capivara Comércio Ltda",
        }
    ]
    servico = executar("capivara_fiscal", {"acao": "nota_linha", "entrada": NFSE}, {})["resultado"]
    assert servico["tipo"] == "NFS-e" and servico["iss"] == 4
    assert (
        executar("capivara_fiscal", {"acao": "nota_itens", "entrada": NFSE}, {})["resultado"] == []
    )
    with pytest.raises(ValueError, match="nem base64"):
        executar("capivara_fiscal", {"acao": "nota_ler", "entrada": "isso não é xml"}, {})
    with pytest.raises(ValueError, match="Informe o XML"):
        executar("capivara_fiscal", {"acao": "nota_ler", "entrada": ""}, {})
