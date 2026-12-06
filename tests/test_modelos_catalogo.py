"""Roda cada modelo do catálogo declarativo de ponta a ponta num banco sintético."""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta

import pytest

from app import connectors, db, modelos_prontos
from app.config import PASTA_DADOS
from app.engine import executar_workflow
from app.gatilhos import agora_local
from app.modelos_catalogo import compilar
from app.modelos_fichas import FICHAS

_UNIDADES = {"dias": 86400, "horas": 3600, "minutos": 60}
_SOBRA = re.compile(r"\{\{|\}\}|\[(nome|id|data|link|loja|status|coluna_[a-z_]+)\]")
MODELOS_FICHAS, _, _ = compilar(FICHAS)


def _valor_data(ficha) -> str:
    g = ficha.gatilho
    agora = agora_local()
    if g.modo != "prazo":
        return agora.strftime("%Y-%m-%d %H:%M:%S")
    delta = timedelta(seconds=g.quantidade * _UNIDADES[g.unidade])
    if g.quando == "antes":
        if not g.quantidade:
            return agora.strftime("%Y-%m-%d")
        return (agora + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    return (agora - delta - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")


def _banco_sintetico(modelo: dict, ficha) -> str:
    """Cria as tabelas que o modelo declara e um registro que dispara o gatilho."""
    padroes = {p["nome"]: p["padrao"] for p in modelo["parametros"]}
    tabelas: dict[str, dict[str, str]] = {}
    for parametro in modelo["parametros"]:
        if parametro["lista"] != "colunas":
            continue
        tabela = padroes[parametro["tabela_param"]]
        tabelas.setdefault(tabela, {})[parametro["padrao"]] = parametro["nome"]
    arquivo = PASTA_DADOS / "bancos" / f"catalogo-{modelo['id']}.db"
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.unlink(missing_ok=True)
    conexao = sqlite3.connect(arquivo)
    for tabela, colunas in tabelas.items():
        id_coluna = padroes.get(
            "coluna_id_cliente" if tabela == padroes.get("tabela_clientes") else "coluna_id", "id"
        )
        demais = [c for c in colunas if c != id_coluna]
        conexao.execute(
            f'CREATE TABLE "{tabela}" ("{id_coluna}" INTEGER PRIMARY KEY, '
            + ", ".join(f'"{c}" TEXT' for c in demais)
            + ")"
        )
        valores = {}
        for coluna in demais:
            parametro = colunas[coluna]
            if parametro == "coluna_email":
                valores[coluna] = "pessoa@exemplo.com.br"
            elif parametro == "coluna_telefone":
                valores[coluna] = "11999990000"
            elif parametro == "coluna_status":
                valores[coluna] = padroes.get("status_alvo") or "qualquer"
            elif parametro == "coluna_cliente":
                valores[coluna] = "1"
            elif parametro in ("coluna_data", "coluna_atualizado"):
                valores[coluna] = _valor_data(ficha)
            else:
                valores[coluna] = f"valor de {coluna}"
        marcas = ", ".join("?" for _ in valores)
        conexao.execute(
            f'INSERT INTO "{tabela}" ("{id_coluna}", '
            + ", ".join(f'"{c}"' for c in valores)
            + f") VALUES (1, {marcas})",
            list(valores.values()),
        )
    conexao.commit()
    conexao.close()
    nome = f"banco_{modelo['id']}"
    if not db.obter_credencial(nome):
        db.criar_credencial(
            nome, "banco", {"tipo": "sqlite", "arquivo": str(arquivo.relative_to(PASTA_DADOS))}
        )
    return nome


def test_catalogo_gera_114_modelos_em_todas_as_areas():
    assert len(MODELOS_FICHAS) == 114
    assert len(modelos_prontos.MODELOS) == 142
    assert {m["area"] for m in modelos_prontos.MODELOS} == set(modelos_prontos.AREAS)
    for modelo in MODELOS_FICHAS:
        nomes = [p["nome"] for p in modelo["parametros"]]
        assert len(nomes) == len(set(nomes)), modelo["id"]
        if modelo["canal"] == "whatsapp":
            corpo = modelo["whatsapp_template"]["corpo"]
            ficha = next(f for f in FICHAS if f.id == modelo["situacao"])
            assert corpo.count("{{") == len(ficha.whatsapp[3]), modelo["id"]


@pytest.mark.parametrize("modelo", MODELOS_FICHAS, ids=lambda m: m["id"])
def test_modelo_do_catalogo_roda_de_ponta_a_ponta(modelo, monkeypatch):
    ficha = next(f for f in FICHAS if f.id == modelo["situacao"])
    for nome, tipo in [("smtp_cat", "smtp"), ("wa_cat", "whatsapp")]:
        if not db.obter_credencial(nome):
            db.criar_credencial(nome, tipo, {"x": "y"})
    enviados = []
    for funcao in ("_email_enviar", "_whatsapp", "_teams", "_slack"):
        monkeypatch.setattr(
            connectors, funcao, lambda c, *_resto, f=funcao: enviados.append((f, c)) or {"ok": 1}
        )
    valores = {
        "credencial_banco": _banco_sintetico(modelo, ficha),
        "credencial_email": "smtp_cat",
        "credencial_whatsapp": "wa_cat",
        "webhook": "https://exemplo.webhook.office.com/canal",
    }
    workflow = modelos_prontos.usar(modelo["id"], valores)
    execucao = executar_workflow(workflow, {}, "manual")
    assert execucao["status"] == "concluido", execucao["erro"]
    assert len(enviados) == 1
    funcao, config = enviados[0]
    campos = {
        "_email_enviar": ("assunto", "corpo", "para"),
        "_whatsapp": ("parametros", "para"),
        "_teams": ("texto",),
        "_slack": ("texto",),
    }[funcao]
    textos = [config.get(campo, "") for campo in campos]
    for texto in textos:
        assert texto and not _SOBRA.search(str(texto)), (funcao, texto)
    if funcao == "_email_enviar":
        assert config["para"] == "pessoa@exemplo.com.br"
    if funcao == "_whatsapp":
        assert config["para"] == "11999990000"
        assert "valor de" in config["parametros"] or ficha.whatsapp[3] == ["[nome]", "[id]"]
