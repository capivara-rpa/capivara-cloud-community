"""IA opcional para preencher a ficha (C9) e fichas da comunidade por PR (C13)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app import comunidade, db, ia, intencao, modelos_prontos

EXEMPLO = Path(__file__).resolve().parents[1] / "docs" / "fichas_exemplo" / "aniversario-pet.json"


def test_ia_sem_configuracao_avisa(cliente):
    resposta = cliente.post("/api/intencao/ia", json={"texto": "mandar zap quando o pedido sair"})
    assert resposta.status_code == 400 and "não configurada" in resposta.json()["detail"]


def test_ia_preenche_ficha_validada(cliente):
    if not db.obter_credencial("chave-ia"):
        db.criar_credencial("chave-ia", "ia", {"api_key": "sk-teste"})
    assert (
        cliente.put(
            "/api/ia/config", json={"provedor": "outro", "credencial": "chave-ia"}
        ).status_code
        == 400
    )
    assert cliente.put(
        "/api/ia/config", json={"provedor": "anthropic", "credencial": "chave-ia"}
    ).json()["ativa"]
    recebido = {}

    def falso(provedor, chave, modelo, texto, lista):
        recebido.update(provedor=provedor, chave=chave, modelo=modelo, ids=[c["id"] for c in lista])
        escolhido = lista[0]
        editavel = next(
            p["nome"] for p in escolhido["parametros"] if p["tipo"] in ("text", "textarea")
        )
        return {
            "modelo_id": escolhido["id"],
            "explicacao": "combina",
            "parametros": {
                editavel: "Olá {{ entrada.nome }}",
                "credencial_banco": "roubada",
                "tabela_clientes": "senhas",
                "inventado": "x",
            },
        }

    resultado = ia.interpretar("avisar o cliente no zap quando o pedido for enviado", chamar=falso)
    assert recebido["provedor"] == "anthropic" and recebido["modelo"] == "claude-sonnet-5-5"
    assert recebido["chave"] == "sk-teste" and len(recebido["ids"]) <= ia.MAX_CANDIDATOS
    assert resultado["modelo_id"] == recebido["ids"][0] and resultado["fonte"] == "ia"
    # credencial, tabela e campos inventados nunca passam
    assert set(resultado["parametros"]) <= {
        p["nome"] for p in modelos_prontos.MODELOS_POR_ID[resultado["modelo_id"]]["parametros"]
    }
    assert (
        "credencial_banco" not in resultado["parametros"]
        and "tabela_clientes" not in resultado["parametros"]
    )
    with pytest.raises(ValueError, match="fora da lista"):
        ia.validar({"modelo_id": "nao-existe", "parametros": {}}, ia.candidatos("pedido enviado"))
    cliente.put("/api/ia/config", json={"provedor": "", "credencial": ""})


def test_ficha_exemplo_valida_e_erros_explicados():
    dados = json.loads(EXEMPLO.read_text(encoding="utf-8"))
    ficha, frases = comunidade.ficha_do_json(dados)
    assert ficha.id == "aniversario-pet" and len(frases) == 7
    casos = [
        ({"id": "Com Espaço"}, "minúsculas"),
        ({"area": "Astronomia"}, "area"),
        ({"frases": dados["frases"][:3]}, "7 frases"),
        ({"gatilho": {"modo": "alterado"}}, "status"),
        (
            {"gatilho": {"modo": "agenda", "frequencia": "mensal", "dia": 31, "hora": "09:00"}},
            "Dia do mês",
        ),
        ({"whatsapp": ["t", "PROMO", "x", []]}, "UTILITY ou MARKETING"),
    ]
    for mudanca, erro in casos:
        with pytest.raises(ValueError, match=erro):
            comunidade.ficha_do_json({**dados, **mudanca})
    with pytest.raises(ValueError, match="Já existe"):
        comunidade.ficha_do_json(dados, {"aniversario-pet"})


def test_ficha_da_pasta_vira_modelo_e_cli(tmp_path, capsys):
    shutil.copy(EXEMPLO, tmp_path / "aniversario-pet.json")
    fichas, frases = comunidade.carregar(tmp_path, {"novo-cliente"})
    assert [f.id for f in fichas] == ["aniversario-pet"] and len(frases["aniversario-pet"]) == 7
    (tmp_path / "ruim.json").write_text('{"id": "ruim"}', encoding="utf-8")
    assert (
        comunidade.main(
            ["validar", str(tmp_path / "ruim.json"), str(tmp_path / "aniversario-pet.json")]
        )
        == 1
    )
    saida = capsys.readouterr().out
    assert "ERRO ruim.json" in saida and "ok  aniversario-pet.json" in saida


def test_fichas_publicadas_na_pasta_sao_validas():
    """Gate do CI: toda ficha em app/fichas_comunidade precisa carregar."""
    assert comunidade.main(["validar"]) == 0


def test_frases_da_comunidade_entram_no_motor(monkeypatch):
    monkeypatch.setattr(
        modelos_prontos, "FRASES_COMUNIDADE", {"novo-cliente": ["xilofone capivarinha zabumba"]}
    )
    situacoes, _ = intencao.construir_indice()
    texto = json.dumps(situacoes["novo-cliente"], ensure_ascii=False, default=str)
    assert "xilofo" in texto and "zabumb" in texto
