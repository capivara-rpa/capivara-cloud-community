"""Fiscal brasileiro: consultas de CNPJ/CEP e leitura de notas (NF-e, NFC-e e NFS-e).

Sem certificado digital e sem dependência nova::

    from app.capivara.fiscal import consultar_cnpj, consultar_cep, ler_nota

    empresa = consultar_cnpj("00.000.000/0001-91")
    empresa["razao_social"], empresa["situacao"], empresa["simples"]

    endereco = consultar_cep("01310-100")
    endereco["logradouro"], endereco["cidade"], endereco["uf"]

    nota = ler_nota("nota.xml")            # NF-e, NFC-e ou NFS-e (detecta sozinho)
    nota["emitente"]["nome"], nota["totais"]["valor_nota"]

    notas_para_excel("C:/notas/novembro", "novembro.xlsx")   # abas Notas, Itens e Erros

Consultas usam APIs públicas e gratuitas (BrasilAPI, ViaCEP e, de reserva, ReceitaWS);
se a primeira falhar ou estiver no limite de uso, a próxima é tentada. A leitura de XML
aceita o arquivo da nota autorizada (``nfeProc``) ou só a ``NFe``; para NFS-e, o padrão
nacional (Ambiente Nacional) e o ABRASF usado pela maioria das prefeituras.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from .erros import ErroRPA, logger
from .validacao import (
    formatar_cep,
    formatar_cnpj,
    limpar_digitos,
    validar_cep,
    validar_cnpj,
)

TEMPO_LIMITE = 15
_CABECALHOS = {"Accept": "application/json", "User-Agent": "capivara-rpa"}

URL_BRASILAPI_CNPJ = "https://brasilapi.com.br/api/cnpj/v1/{cnpj}"
URL_RECEITAWS_CNPJ = "https://receitaws.com.br/v1/cnpj/{cnpj}"
URL_VIACEP = "https://viacep.com.br/ws/{cep}/json/"
URL_BRASILAPI_CEP = "https://brasilapi.com.br/api/cep/v1/{cep}"


class _NaoEncontrado(Exception):
    """A fonte respondeu que o documento não existe (não adianta tentar outra)."""


# ----------------------------------------------------------------------
# Utilitários
# ----------------------------------------------------------------------
def _numero(valor: Any) -> float | None:
    if valor in (None, ""):
        return None
    try:
        if isinstance(valor, int | float):
            return float(valor)
        return float(str(valor).replace(",", "."))
    except ValueError:
        return None


def _data_iso(valor: Any) -> str | None:
    """'03/11/2026' ou '2026-11-03' → '2026-11-03'."""
    texto = str(valor or "").strip()
    if not texto:
        return None
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto[:10], formato).date().isoformat()
        except ValueError:
            continue
    return texto


def _get_json(url: str, timeout: int) -> Any:
    import httpx  # no Cloud: httpx (na biblioteca: requests)

    resposta = httpx.get(url, headers=_CABECALHOS, timeout=timeout, follow_redirects=True)
    if resposta.status_code in (400, 404):
        if '"service_error"' in resposta.text:  # BrasilAPI: os serviços dela falharam
            raise RuntimeError(f"HTTP {resposta.status_code}: serviços da fonte com erro")
        raise _NaoEncontrado(resposta.text[:200])
    resposta.raise_for_status()
    return resposta.json()


def _consultar(
    rotulo: str, fontes: list[tuple[str, str, Callable[[Any], dict]]], timeout: int
) -> dict[str, Any]:
    falhas = []
    for nome, url, normalizar in fontes:
        try:
            dados = normalizar(_get_json(url, timeout))
        except _NaoEncontrado as exc:
            raise ErroRPA(f"{rotulo} não encontrado.") from exc
        except Exception as exc:  # noqa: BLE001 - rede, limite de uso, resposta estranha
            falhas.append(f"{nome}: {exc}")
            logger.warning(f"[fiscal] {nome} falhou ({exc}); tentando a próxima fonte")
            continue
        dados["fonte"] = nome
        return dados
    raise ErroRPA(f"Não foi possível consultar {rotulo}: " + " | ".join(falhas))


# ----------------------------------------------------------------------
# CNPJ
# ----------------------------------------------------------------------
def _cnpj_brasilapi(dados: dict) -> dict[str, Any]:
    return {
        "cnpj": formatar_cnpj(dados.get("cnpj") or ""),
        "razao_social": dados.get("razao_social") or "",
        "nome_fantasia": dados.get("nome_fantasia") or "",
        "situacao": (dados.get("descricao_situacao_cadastral") or "").upper(),
        "abertura": _data_iso(dados.get("data_inicio_atividade")),
        "cnae_principal": {
            "codigo": str(dados.get("cnae_fiscal") or ""),
            "descricao": dados.get("cnae_fiscal_descricao") or "",
        },
        "cnaes_secundarios": [
            {"codigo": str(c.get("codigo") or ""), "descricao": c.get("descricao") or ""}
            for c in dados.get("cnaes_secundarios") or []
            if c.get("codigo")
        ],
        "natureza_juridica": dados.get("natureza_juridica") or "",
        "porte": dados.get("porte") or "",
        "capital_social": _numero(dados.get("capital_social")),
        "simples": dados.get("opcao_pelo_simples"),
        "mei": dados.get("opcao_pelo_mei"),
        "endereco": {
            "logradouro": " ".join(
                p for p in (dados.get("descricao_tipo_de_logradouro"), dados.get("logradouro")) if p
            ),
            "numero": dados.get("numero") or "",
            "complemento": dados.get("complemento") or "",
            "bairro": dados.get("bairro") or "",
            "cidade": dados.get("municipio") or "",
            "uf": dados.get("uf") or "",
            "cep": formatar_cep(dados["cep"]) if validar_cep(dados.get("cep") or "") else "",
        },
        "telefone": dados.get("ddd_telefone_1") or "",
        "email": (dados.get("email") or "").lower(),
        "socios": [
            {"nome": s.get("nome_socio") or "", "qualificacao": s.get("qualificacao_socio") or ""}
            for s in dados.get("qsa") or []
        ],
    }


def _cnpj_receitaws(dados: dict) -> dict[str, Any]:
    if str(dados.get("status")).upper() == "ERROR":
        mensagem = str(dados.get("message") or "")
        if "inválido" in mensagem.lower() or "not found" in mensagem.lower():
            raise _NaoEncontrado(mensagem)
        raise RuntimeError(mensagem or "erro na ReceitaWS")
    principal = (dados.get("atividade_principal") or [{}])[0]
    simples = dados.get("simples") or {}
    simei = dados.get("simei") or {}
    return {
        "cnpj": formatar_cnpj(dados.get("cnpj") or ""),
        "razao_social": dados.get("nome") or "",
        "nome_fantasia": dados.get("fantasia") or "",
        "situacao": (dados.get("situacao") or "").upper(),
        "abertura": _data_iso(dados.get("abertura")),
        "cnae_principal": {
            "codigo": limpar_digitos(principal.get("code") or ""),
            "descricao": principal.get("text") or "",
        },
        "cnaes_secundarios": [
            {"codigo": limpar_digitos(c.get("code") or ""), "descricao": c.get("text") or ""}
            for c in dados.get("atividades_secundarias") or []
            if limpar_digitos(c.get("code") or "").strip("0")
        ],
        "natureza_juridica": dados.get("natureza_juridica") or "",
        "porte": dados.get("porte") or "",
        "capital_social": _numero(dados.get("capital_social")),
        "simples": simples.get("optante") if simples else None,
        "mei": simei.get("optante") if simei else None,
        "endereco": {
            "logradouro": dados.get("logradouro") or "",
            "numero": dados.get("numero") or "",
            "complemento": dados.get("complemento") or "",
            "bairro": dados.get("bairro") or "",
            "cidade": dados.get("municipio") or "",
            "uf": dados.get("uf") or "",
            "cep": formatar_cep(dados["cep"]) if validar_cep(dados.get("cep") or "") else "",
        },
        "telefone": dados.get("telefone") or "",
        "email": (dados.get("email") or "").lower(),
        "socios": [
            {"nome": s.get("nome") or "", "qualificacao": s.get("qual") or ""}
            for s in dados.get("qsa") or []
        ],
    }


def consultar_cnpj(cnpj: str | int, timeout: int = TEMPO_LIMITE) -> dict[str, Any]:
    """Dados públicos de uma empresa na Receita Federal.

    Devolve ``cnpj``, ``razao_social``, ``nome_fantasia``, ``situacao`` (ex.: ``ATIVA``),
    ``abertura`` (``AAAA-MM-DD``), ``cnae_principal``, ``cnaes_secundarios``,
    ``natureza_juridica``, ``porte``, ``capital_social``, ``simples``/``mei`` (``True``,
    ``False`` ou ``None`` se a fonte não informar), ``endereco``, ``telefone``, ``email``,
    ``socios`` e ``fonte``. CNPJ inválido ou inexistente → ``ErroRPA``.
    """
    digitos = limpar_digitos(cnpj)
    if isinstance(cnpj, int):  # número perde o zero à esquerda
        digitos = digitos.zfill(14)
    if not validar_cnpj(digitos):
        raise ErroRPA(f"CNPJ inválido: {cnpj}")
    dados = _consultar(
        f"CNPJ {formatar_cnpj(digitos)}",
        [
            ("BrasilAPI", URL_BRASILAPI_CNPJ.format(cnpj=digitos), _cnpj_brasilapi),
            ("ReceitaWS", URL_RECEITAWS_CNPJ.format(cnpj=digitos), _cnpj_receitaws),
        ],
        timeout,
    )
    logger.info(f"[fiscal] CNPJ {dados['cnpj']}: {dados['razao_social']} ({dados['situacao']})")
    return dados


# ----------------------------------------------------------------------
# CEP
# ----------------------------------------------------------------------
def _cep_viacep(dados: dict) -> dict[str, Any]:
    if dados.get("erro"):
        raise _NaoEncontrado("CEP inexistente")
    return {
        "cep": formatar_cep(dados.get("cep") or ""),
        "logradouro": dados.get("logradouro") or "",
        "complemento": dados.get("complemento") or "",
        "bairro": dados.get("bairro") or "",
        "cidade": dados.get("localidade") or "",
        "uf": dados.get("uf") or "",
        "ibge": dados.get("ibge") or "",
        "ddd": dados.get("ddd") or "",
    }


def _cep_brasilapi(dados: dict) -> dict[str, Any]:
    return {
        "cep": formatar_cep(dados.get("cep") or ""),
        "logradouro": dados.get("street") or "",
        "complemento": "",
        "bairro": dados.get("neighborhood") or "",
        "cidade": dados.get("city") or "",
        "uf": dados.get("state") or "",
        "ibge": "",
        "ddd": "",
    }


def consultar_cep(cep: str | int, timeout: int = TEMPO_LIMITE) -> dict[str, Any]:
    """Endereço de um CEP: ``cep``, ``logradouro``, ``complemento``, ``bairro``, ``cidade``,
    ``uf``, ``ibge`` (código do município), ``ddd`` e ``fonte``.

    CEP inválido ou inexistente → ``ErroRPA``.
    """
    digitos = limpar_digitos(cep)
    if isinstance(cep, int):  # 1310100 → 01310100
        digitos = digitos.zfill(8)
    if not validar_cep(digitos):
        raise ErroRPA(f"CEP inválido: {cep}")
    dados = _consultar(
        f"CEP {formatar_cep(digitos)}",
        [
            ("ViaCEP", URL_VIACEP.format(cep=digitos), _cep_viacep),
            ("BrasilAPI", URL_BRASILAPI_CEP.format(cep=digitos), _cep_brasilapi),
        ],
        timeout,
    )
    logger.info(
        f"[fiscal] CEP {dados['cep']}: {dados['logradouro']}, {dados['cidade']}/{dados['uf']}"
    )
    return dados


# ----------------------------------------------------------------------
# XML: utilitários (por nome local, ignorando namespace)
# ----------------------------------------------------------------------
def _nome(no: ET.Element) -> str:
    return no.tag.rsplit("}", 1)[-1]


def _filho(no: ET.Element | None, *caminho: str) -> ET.Element | None:
    """Desce pelos filhos diretos com os nomes dados (``None`` se faltar algum)."""
    for parte in caminho:
        if no is None:
            return None
        no = next((f for f in no if _nome(f) == parte), None)
    return no


def _busca(no: ET.Element | None, nome: str) -> ET.Element | None:
    """Primeiro descendente com o nome dado."""
    if no is None:
        return None
    return next((d for d in no.iter() if d is not no and _nome(d) == nome), None)


def _primeiro(*nos: ET.Element | None) -> ET.Element | None:
    """Primeiro nó que existe (``or`` não serve: elemento sem filhos é "falso")."""
    return next((no for no in nos if no is not None), None)


def _grupo(no: ET.Element | None, nome: str) -> ET.Element | None:
    """Primeiro filho de um grupo de imposto (ex.: PIS → PISAliq, ICMS → ICMS00)."""
    grupo = _filho(no, nome)
    return next(iter(grupo), None) if grupo is not None else None


def _texto(no: ET.Element | None, *caminho: str) -> str:
    alvo = _filho(no, *caminho) if caminho else no
    return (alvo.text or "").strip() if alvo is not None else ""


def _valor(no: ET.Element | None, *caminho: str) -> float | None:
    return _numero(_texto(no, *caminho))


def _carregar_xml(origem: str | Path | bytes) -> tuple[ET.Element, str]:
    """Aceita caminho, texto XML ou bytes. Devolve (raiz, nome do arquivo)."""
    nome = ""
    if isinstance(origem, bytes):
        dados = origem
    elif isinstance(origem, Path) or not str(origem).lstrip().startswith("<"):
        caminho = Path(origem)
        if not caminho.is_file():
            raise ErroRPA(f"Arquivo não encontrado: {caminho}")
        dados, nome = caminho.read_bytes(), caminho.name
    else:
        dados = str(origem).encode("utf-8")
    if b"<!DOCTYPE" in dados[:2048].upper() or b"<!ENTITY" in dados.upper():
        raise ErroRPA("XML com DOCTYPE/ENTITY não é aceito (proteção contra XML malicioso).")
    try:
        return ET.fromstring(dados), nome
    except ET.ParseError as exc:
        raise ErroRPA(f"XML inválido{f' ({nome})' if nome else ''}: {exc}") from exc


def _documento(no: ET.Element | None) -> str:
    for campo in ("CNPJ", "CPF", "Cnpj", "Cpf", "idEstrangeiro", "NIF"):
        valor = _texto(_busca(no, campo)) if no is not None else ""
        if valor:
            return valor
    return ""


def _endereco_nfe(no: ET.Element | None) -> dict[str, str]:
    return {
        "logradouro": _texto(no, "xLgr"),
        "numero": _texto(no, "nro"),
        "complemento": _texto(no, "xCpl"),
        "bairro": _texto(no, "xBairro"),
        "cidade": _texto(no, "xMun"),
        "uf": _texto(no, "UF"),
        "cep": _texto(no, "CEP"),
    }


# ----------------------------------------------------------------------
# NF-e / NFC-e
# ----------------------------------------------------------------------
_TIPO_PAGAMENTO = {
    "01": "dinheiro",
    "02": "cheque",
    "03": "cartao_credito",
    "04": "cartao_debito",
    "05": "credito_loja",
    "10": "vale_alimentacao",
    "11": "vale_refeicao",
    "12": "vale_presente",
    "13": "vale_combustivel",
    "15": "boleto",
    "16": "deposito",
    "17": "pix",
    "18": "transferencia",
    "19": "fidelidade",
    "90": "sem_pagamento",
    "99": "outros",
}
_TOTAIS_NFE = {
    "base_icms": "vBC",
    "icms": "vICMS",
    "icms_desonerado": "vICMSDeson",
    "fcp": "vFCP",
    "base_icms_st": "vBCST",
    "icms_st": "vST",
    "produtos": "vProd",
    "frete": "vFrete",
    "seguro": "vSeg",
    "desconto": "vDesc",
    "ii": "vII",
    "ipi": "vIPI",
    "pis": "vPIS",
    "cofins": "vCOFINS",
    "outros": "vOutro",
    "valor_nota": "vNF",
    "tributos_aproximados": "vTotTrib",
}


def _item_nfe(det: ET.Element) -> dict[str, Any]:
    prod, imposto = _filho(det, "prod"), _filho(det, "imposto")
    icms = _grupo(imposto, "ICMS")
    return {
        "item": int(det.get("nItem") or 0),
        "codigo": _texto(prod, "cProd"),
        "ean": _texto(prod, "cEAN"),
        "descricao": _texto(prod, "xProd"),
        "ncm": _texto(prod, "NCM"),
        "cfop": _texto(prod, "CFOP"),
        "unidade": _texto(prod, "uCom"),
        "quantidade": _valor(prod, "qCom"),
        "valor_unitario": _valor(prod, "vUnCom"),
        "valor_total": _valor(prod, "vProd"),
        "desconto": _valor(prod, "vDesc"),
        "frete": _valor(prod, "vFrete"),
        "cst_icms": _texto(icms, "CST") or _texto(icms, "CSOSN"),
        "base_icms": _valor(icms, "vBC"),
        "aliquota_icms": _valor(icms, "pICMS"),
        "icms": _valor(icms, "vICMS"),
        "icms_st": _valor(icms, "vICMSST"),
        "ipi": _valor(_filho(imposto, "IPI", "IPITrib"), "vIPI"),
        "pis": _valor(_grupo(imposto, "PIS"), "vPIS"),
        "cofins": _valor(_grupo(imposto, "COFINS"), "vCOFINS"),
        "informacoes": _texto(det, "infAdProd"),
    }


def _nfe_de(raiz: ET.Element, arquivo: str = "") -> dict[str, Any]:
    inf = _busca(raiz, "infNFe") if _nome(raiz) != "infNFe" else raiz
    if inf is None:
        raise ErroRPA("Não é um XML de NF-e/NFC-e (infNFe não encontrado).")
    ide, emit, dest = _filho(inf, "ide"), _filho(inf, "emit"), _filho(inf, "dest")
    total = _filho(inf, "total", "ICMSTot")
    prot = _busca(raiz, "infProt")
    status = _texto(prot, "cStat")
    modelo = _texto(ide, "mod")
    chave = (inf.get("Id") or "").removeprefix("NFe") or _texto(prot, "chNFe")
    nota = {
        "tipo": "NFC-e" if modelo == "65" else "NF-e",
        "arquivo": arquivo,
        "chave": chave,
        "numero": _texto(ide, "nNF"),
        "serie": _texto(ide, "serie"),
        "modelo": modelo,
        "emissao": _texto(ide, "dhEmi") or _texto(ide, "dEmi"),
        "natureza_operacao": _texto(ide, "natOp"),
        "operacao": "entrada" if _texto(ide, "tpNF") == "0" else "saida",
        "ambiente": "homologacao" if _texto(ide, "tpAmb") == "2" else "producao",
        "emitente": {
            "documento": _documento(emit),
            "nome": _texto(emit, "xNome"),
            "fantasia": _texto(emit, "xFant"),
            "ie": _texto(emit, "IE"),
            "crt": _texto(emit, "CRT"),
            "endereco": _endereco_nfe(_filho(emit, "enderEmit")),
        },
        "destinatario": {
            "documento": _documento(dest),
            "nome": _texto(dest, "xNome"),
            "ie": _texto(dest, "IE"),
            "email": _texto(dest, "email"),
            "endereco": _endereco_nfe(_filho(dest, "enderDest")),
        },
        "itens": [_item_nfe(det) for det in inf if _nome(det) == "det"],
        "totais": {campo: _valor(total, tag) for campo, tag in _TOTAIS_NFE.items()},
        "pagamentos": [
            {
                "forma": _TIPO_PAGAMENTO.get(_texto(det, "tPag"), _texto(det, "tPag")),
                "valor": _valor(det, "vPag"),
            }
            for det in _primeiro(_filho(inf, "pag"), ET.Element("pag"))
            if _nome(det) == "detPag"
        ],
        "informacoes": _texto(_filho(inf, "infAdic"), "infCpl"),
        "protocolo": {
            "numero": _texto(prot, "nProt"),
            "data": _texto(prot, "dhRecbto"),
            "status": status,
            "motivo": _texto(prot, "xMotivo"),
        },
        "autorizada": status in ("100", "150"),
    }
    return nota


def ler_nfe(origem: str | Path | bytes) -> dict[str, Any]:
    """Lê o XML de uma NF-e (modelo 55) ou NFC-e (65).

    ``origem``: caminho do arquivo, texto XML ou bytes. Devolve ``chave``, ``numero``,
    ``serie``, ``emissao``, ``operacao`` (entrada/saida), ``emitente``, ``destinatario``,
    ``itens`` (com NCM, CFOP, quantidade, valores e impostos), ``totais``, ``pagamentos``,
    ``protocolo`` e ``autorizada`` (``True`` quando há protocolo 100/150).
    """
    raiz, arquivo = _carregar_xml(origem)
    nota = _nfe_de(raiz, arquivo)
    logger.info(
        f"[fiscal] {nota['tipo']} {nota['numero']} de {nota['emitente']['nome']}: "
        f"R$ {nota['totais']['valor_nota'] or 0:.2f}, {len(nota['itens'])} item(ns)"
    )
    return nota


# ----------------------------------------------------------------------
# NFS-e (padrão nacional e ABRASF)
# ----------------------------------------------------------------------
def _nfse_nacional(raiz: ET.Element, arquivo: str) -> dict[str, Any]:
    inf = _busca(raiz, "infNFSe") if _nome(raiz) != "infNFSe" else raiz
    dps = _busca(inf, "infDPS")
    emit, toma = _filho(inf, "emit"), _filho(dps, "toma")
    valores_nfse, valores_dps = _filho(inf, "valores"), _filho(dps, "valores")
    serv = _filho(dps, "serv")
    trib_mun = _busca(valores_dps, "tribMun")
    retido = _texto(trib_mun, "tpRetISSQN")
    return {
        "tipo": "NFS-e",
        "padrao": "nacional",
        "arquivo": arquivo,
        "chave": (inf.get("Id") or "").removeprefix("NFS"),
        "numero": _texto(inf, "nNFSe"),
        "codigo_verificacao": "",
        "emissao": _texto(dps, "dhEmi") or _texto(inf, "dhProc"),
        "competencia": _texto(dps, "dCompet"),
        "municipio": _texto(inf, "xLocPrestacao") or _texto(inf, "xLocEmi"),
        "prestador": {
            "documento": _documento(emit),
            "nome": _texto(emit, "xNome"),
            "inscricao_municipal": _texto(emit, "IM"),
            "email": _texto(emit, "email"),
        },
        "tomador": {
            "documento": _documento(toma),
            "nome": _texto(toma, "xNome"),
            "inscricao_municipal": _texto(toma, "IM"),
            "email": _texto(toma, "email"),
        },
        "servico": {
            "codigo": _texto(_filho(serv, "cServ"), "cTribNac"),
            "codigo_municipal": _texto(_filho(serv, "cServ"), "cTribMun"),
            "descricao": _texto(_filho(serv, "cServ"), "xDescServ"),
        },
        "valores": {
            "servicos": _valor(_busca(valores_dps, "vServPrest"), "vServ"),
            "deducoes": _valor(_busca(valores_dps, "vDedRed"), "vDR"),
            "base_calculo": _valor(valores_nfse, "vBC"),
            "aliquota": _valor(valores_nfse, "pAliqAplic"),
            "iss": _valor(valores_nfse, "vISSQN"),
            "iss_retido": retido == "2" if retido else None,
            "retencoes": _valor(valores_nfse, "vTotalRet"),
            "pis": _valor(_busca(valores_dps, "piscofins"), "vPis"),
            "cofins": _valor(_busca(valores_dps, "piscofins"), "vCofins"),
            "inss": _valor(_busca(valores_dps, "tribFed"), "vRetCP"),
            "ir": _valor(_busca(valores_dps, "tribFed"), "vRetIRRF"),
            "csll": _valor(_busca(valores_dps, "tribFed"), "vRetCSLL"),
            "liquido": _valor(valores_nfse, "vLiq"),
        },
    }


def _nfse_abrasf(raiz: ET.Element, arquivo: str) -> dict[str, Any]:
    inf = _busca(raiz, "InfNfse") if _nome(raiz) != "InfNfse" else raiz
    declaracao = _primeiro(
        _busca(inf, "InfDeclaracaoPrestacaoServico"), _busca(raiz, "InfDeclaracaoPrestacaoServico")
    )
    base = _primeiro(declaracao, inf)  # ABRASF 2.x × 1.0
    servico = _filho(base, "Servico")
    valores = _filho(servico, "Valores")
    valores_nfse = _filho(inf, "ValoresNfse")
    prestador = _filho(inf, "PrestadorServico")
    tomador = _primeiro(
        _filho(base, "Tomador"), _filho(base, "TomadorServico"), _filho(inf, "TomadorServico")
    )
    retido = _texto(valores, "IssRetido") or _texto(servico, "IssRetido")

    def valor(campo: str) -> float | None:
        resultado = _valor(valores_nfse, campo)
        return resultado if resultado is not None else _valor(valores, campo)

    contato = _filho(tomador, "Contato")
    return {
        "tipo": "NFS-e",
        "padrao": "abrasf",
        "arquivo": arquivo,
        "chave": "",
        "numero": _texto(inf, "Numero"),
        "codigo_verificacao": _texto(inf, "CodigoVerificacao"),
        "emissao": _texto(inf, "DataEmissao"),
        "competencia": _texto(base, "Competencia") or _texto(inf, "Competencia"),
        "municipio": _texto(servico, "CodigoMunicipio")
        or _texto(_filho(inf, "OrgaoGerador"), "CodigoMunicipio"),
        "prestador": {
            "documento": _documento(prestador) or _documento(_filho(base, "Prestador")),
            "nome": _texto(prestador, "RazaoSocial"),
            "inscricao_municipal": _texto(_busca(prestador, "InscricaoMunicipal"))
            or _texto(_busca(_filho(base, "Prestador"), "InscricaoMunicipal")),
            "email": _texto(_busca(prestador, "Email")),
        },
        "tomador": {
            "documento": _documento(_filho(tomador, "IdentificacaoTomador")),
            "nome": _texto(tomador, "RazaoSocial"),
            "inscricao_municipal": _texto(_busca(tomador, "InscricaoMunicipal")),
            "email": _texto(contato, "Email"),
        },
        "servico": {
            "codigo": _texto(servico, "ItemListaServico"),
            "codigo_municipal": _texto(servico, "CodigoTributacaoMunicipio"),
            "descricao": _texto(servico, "Discriminacao"),
        },
        "valores": {
            "servicos": _valor(valores, "ValorServicos"),
            "deducoes": _valor(valores, "ValorDeducoes"),
            "base_calculo": valor("BaseCalculo"),
            "aliquota": valor("Aliquota"),
            "iss": valor("ValorIss"),
            "iss_retido": retido == "1" if retido else None,
            "retencoes": None,
            "pis": _valor(valores, "ValorPis"),
            "cofins": _valor(valores, "ValorCofins"),
            "inss": _valor(valores, "ValorInss"),
            "ir": _valor(valores, "ValorIr"),
            "csll": _valor(valores, "ValorCsll"),
            "liquido": valor("ValorLiquidoNfse"),
        },
    }


def _nfse_de(raiz: ET.Element, arquivo: str = "") -> dict[str, Any]:
    if _nome(raiz) == "infNFSe" or _busca(raiz, "infNFSe") is not None:
        return _nfse_nacional(raiz, arquivo)
    if _nome(raiz) == "InfNfse" or _busca(raiz, "InfNfse") is not None:
        return _nfse_abrasf(raiz, arquivo)
    raise ErroRPA("Não é um XML de NFS-e (padrão nacional ou ABRASF).")


def ler_nfse(origem: str | Path | bytes) -> dict[str, Any]:
    """Lê o XML de uma NFS-e — padrão nacional (Ambiente Nacional) ou ABRASF 1.0/2.x.

    Devolve ``padrao``, ``numero``, ``codigo_verificacao``, ``emissao``, ``competencia``,
    ``municipio``, ``prestador``, ``tomador``, ``servico`` (código, código municipal,
    descrição) e ``valores`` (serviços, base, alíquota, ISS, ISS retido, retenções, líquido).
    """
    raiz, arquivo = _carregar_xml(origem)
    nota = _nfse_de(raiz, arquivo)
    logger.info(
        f"[fiscal] NFS-e {nota['numero']} ({nota['padrao']}) de {nota['prestador']['nome']}: "
        f"R$ {nota['valores']['servicos'] or 0:.2f}"
    )
    return nota


def ler_nota(origem: str | Path | bytes) -> dict[str, Any]:
    """Lê NF-e, NFC-e ou NFS-e, descobrindo o tipo pelo conteúdo do XML."""
    raiz, arquivo = _carregar_xml(origem)
    if _nome(raiz) == "infNFe" or _busca(raiz, "infNFe") is not None:
        nota = _nfe_de(raiz, arquivo)
    else:
        nota = _nfse_de(raiz, arquivo)
    logger.info(
        f"[fiscal] {nota['tipo']} {nota['numero']} lida{f' ({arquivo})' if arquivo else ''}"
    )
    return nota


# ----------------------------------------------------------------------
# Planilha
# ----------------------------------------------------------------------
_COLUNAS_NOTAS = [
    ("Tipo", "tipo"),
    ("Número", "numero"),
    ("Série", "serie"),
    ("Emissão", "emissao"),
    ("Operação", "operacao"),
    ("Emitente/Prestador CNPJ", "emitente_documento"),
    ("Emitente/Prestador", "emitente_nome"),
    ("Destinatário/Tomador doc.", "destinatario_documento"),
    ("Destinatário/Tomador", "destinatario_nome"),
    ("Valor total", "valor_total"),
    ("Produtos/Serviços", "valor_produtos"),
    ("Desconto", "desconto"),
    ("Frete", "frete"),
    ("ICMS", "icms"),
    ("ICMS ST", "icms_st"),
    ("IPI", "ipi"),
    ("PIS", "pis"),
    ("COFINS", "cofins"),
    ("ISS", "iss"),
    ("ISS retido", "iss_retido"),
    ("Valor líquido", "valor_liquido"),
    ("Situação", "situacao"),
    ("Chave/Código", "chave"),
    ("Arquivo", "arquivo"),
]
_COLUNAS_ITENS = [
    ("Número da nota", "numero"),
    ("Emitente", "emitente"),
    ("Item", "item"),
    ("Código", "codigo"),
    ("Descrição", "descricao"),
    ("NCM", "ncm"),
    ("CFOP", "cfop"),
    ("Unidade", "unidade"),
    ("Quantidade", "quantidade"),
    ("Valor unitário", "valor_unitario"),
    ("Valor total", "valor_total"),
    ("Desconto", "desconto"),
    ("ICMS", "icms"),
    ("ICMS ST", "icms_st"),
    ("IPI", "ipi"),
    ("PIS", "pis"),
    ("COFINS", "cofins"),
    ("Chave", "chave"),
]
_MOEDA = {
    "valor_total",
    "valor_produtos",
    "desconto",
    "frete",
    "icms",
    "icms_st",
    "ipi",
    "pis",
    "cofins",
    "iss",
    "valor_liquido",
    "valor_unitario",
}


def _data_excel(texto: str) -> datetime | str:
    try:
        return datetime.fromisoformat(texto).replace(tzinfo=None)
    except (TypeError, ValueError):
        return texto


def _linha_nota(nota: dict[str, Any]) -> dict[str, Any]:
    if nota["tipo"] == "NFS-e":
        valores = nota["valores"]
        return {
            "tipo": "NFS-e",
            "numero": nota["numero"],
            "serie": "",
            "emissao": _data_excel(nota["emissao"]),
            "operacao": "servico",
            "emitente_documento": nota["prestador"]["documento"],
            "emitente_nome": nota["prestador"]["nome"],
            "destinatario_documento": nota["tomador"]["documento"],
            "destinatario_nome": nota["tomador"]["nome"],
            "valor_total": valores["servicos"],
            "valor_produtos": valores["servicos"],
            "desconto": valores["deducoes"],
            "frete": None,
            "icms": None,
            "icms_st": None,
            "ipi": None,
            "pis": valores["pis"],
            "cofins": valores["cofins"],
            "iss": valores["iss"],
            "iss_retido": {True: "sim", False: "não"}.get(valores["iss_retido"], ""),
            "valor_liquido": valores["liquido"],
            "situacao": "emitida",
            "chave": nota["chave"] or nota["codigo_verificacao"],
            "arquivo": nota["arquivo"],
        }
    totais = nota["totais"]
    return {
        "tipo": nota["tipo"],
        "numero": nota["numero"],
        "serie": nota["serie"],
        "emissao": _data_excel(nota["emissao"]),
        "operacao": nota["operacao"],
        "emitente_documento": nota["emitente"]["documento"],
        "emitente_nome": nota["emitente"]["nome"],
        "destinatario_documento": nota["destinatario"]["documento"],
        "destinatario_nome": nota["destinatario"]["nome"],
        "valor_total": totais["valor_nota"],
        "valor_produtos": totais["produtos"],
        "desconto": totais["desconto"],
        "frete": totais["frete"],
        "icms": totais["icms"],
        "icms_st": totais["icms_st"],
        "ipi": totais["ipi"],
        "pis": totais["pis"],
        "cofins": totais["cofins"],
        "iss": None,
        "iss_retido": "",
        "valor_liquido": totais["valor_nota"],
        "situacao": "autorizada"
        if nota["autorizada"]
        else (nota["protocolo"]["motivo"] or "sem protocolo"),
        "chave": nota["chave"],
        "arquivo": nota["arquivo"],
    }


def _arquivos_xml(origem: str | Path | Iterable[str | Path]) -> list[Path]:
    if isinstance(origem, str | Path):
        caminho = Path(origem)
        if caminho.is_dir():
            return sorted(p for p in caminho.rglob("*") if p.suffix.lower() == ".xml")
        return [caminho]
    return [Path(p) for p in origem]


def _aba(planilha: Any, titulo: str, colunas: list[tuple[str, str]], linhas: list[dict]) -> None:
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    aba = planilha.create_sheet(titulo)
    aba.append([rotulo for rotulo, _ in colunas])
    for celula in aba[1]:
        celula.font = Font(bold=True, color="FFFFFF")
        celula.fill = PatternFill("solid", fgColor="1F7A4D")
    for linha in linhas:
        aba.append([linha.get(campo) for _, campo in colunas])
    for indice, (rotulo, campo) in enumerate(colunas, start=1):
        letra = get_column_letter(indice)
        largura = max([len(rotulo)] + [len(str(linha.get(campo) or "")) for linha in linhas[:200]])
        aba.column_dimensions[letra].width = min(max(largura + 2, 10), 60)
        formato = (
            "#,##0.00" if campo in _MOEDA else ("dd/mm/yyyy hh:mm" if campo == "emissao" else None)
        )
        if formato:
            for celula in aba[letra][1:]:
                celula.number_format = formato
    aba.freeze_panes = "A2"
    if linhas:
        aba.auto_filter.ref = aba.dimensions


def notas_para_excel(
    origem: str | Path | Iterable[str | Path], destino: str | Path
) -> dict[str, Any]:
    """Lê vários XMLs (pasta, com subpastas, ou lista de arquivos) e gera uma planilha.

    Abas: **Notas** (uma linha por nota, NF-e e NFS-e juntas), **Itens** (produtos das
    NF-e/NFC-e) e **Erros** (arquivos que não puderam ser lidos — o resto segue).
    Devolve ``{"arquivo", "notas", "itens", "erros"}``. Requer ``capivara-rpa[dados]``.
    """
    try:
        from openpyxl import Workbook
    except ImportError as exc:  # pragma: no cover - depende do ambiente
        raise ErroRPA("Para gerar a planilha instale: pip install 'capivara-rpa[dados]'") from exc

    arquivos = _arquivos_xml(origem)
    if not arquivos:
        raise ErroRPA(f"Nenhum XML encontrado em {origem}")
    notas, itens, erros, vistas = [], [], [], set()
    for arquivo in arquivos:
        try:
            nota = ler_nota(arquivo)
        except ErroRPA as exc:
            erros.append({"arquivo": str(arquivo), "motivo": str(exc)})
            continue
        identidade = (nota["tipo"], nota["chave"] or f"{nota['numero']}-{nota['arquivo']}")
        if identidade in vistas:  # mesma nota em dois arquivos
            continue
        vistas.add(identidade)
        notas.append(_linha_nota(nota))
        for item in nota.get("itens") or []:
            itens.append(
                {
                    **item,
                    "numero": nota["numero"],
                    "emitente": nota["emitente"]["nome"],
                    "chave": nota["chave"],
                }
            )

    planilha = Workbook()
    planilha.remove(planilha.active)
    _aba(planilha, "Notas", _COLUNAS_NOTAS, notas)
    _aba(planilha, "Itens", _COLUNAS_ITENS, itens)
    if erros:
        _aba(planilha, "Erros", [("Arquivo", "arquivo"), ("Motivo", "motivo")], erros)
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    planilha.save(destino)
    logger.success(
        f"[fiscal] planilha {destino.name}: {len(notas)} nota(s), {len(itens)} item(ns)"
        + (f", {len(erros)} erro(s)" if erros else "")
    )
    return {"arquivo": str(destino), "notas": len(notas), "itens": len(itens), "erros": erros}


__all__ = [
    "consultar_cep",
    "consultar_cnpj",
    "ler_nfe",
    "ler_nfse",
    "ler_nota",
    "notas_para_excel",
]
