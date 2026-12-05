"""Fichas da comunidade (C13): modelos novos por pull request, sem escrever Python.

Cada modelo é um arquivo ``app/fichas_comunidade/<id>.json`` com a mesma ficha das
``modelos_fichas.py`` **e** as frases de exemplo do motor de intenção. Ao abrir o PR, o CI
roda ``python -m app.comunidade validar`` (e ``tests/test_comunidade.py``): o JSON precisa
compilar, ter pelo menos 7 frases e não repetir um id existente.

Formato (ver ``docs/FICHAS_COMUNIDADE.md`` e ``docs/fichas_exemplo/``)::

    {
      "id": "aniversario-pet",
      "area": "Saúde e serviços",
      "titulo": "Aniversário do pet",
      "descricao": "No dia do aniversário do pet, o tutor recebe os parabéns.",
      "tabela": ["pets", "Tabela de pets"],
      "gatilho": {"modo": "prazo", "quando": "antes", "quantidade": 0, "unidade": "dias",
                  "data": ["aniversario", "Coluna do aniversário"]},
      "colunas": [["coluna_pet", "Coluna do nome do pet", "nome_pet"]],
      "assunto": "Parabéns, [coluna_pet]!",
      "mensagem": "Olá, [nome]! Hoje é aniversário do [coluna_pet]...",
      "whatsapp": ["aniversario_pet", "MARKETING", "Olá, {{1}}! ...", ["[nome]", "[coluna_pet]"]],
      "passo": "Chegou o aniversário do pet",
      "frases": ["mandar parabéns no aniversário do pet", "..."],
      "autor": "seu-usuario-no-github"
    }
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from .modelos_catalogo import Ficha, Gatilho, compilar

PASTA = Path(__file__).resolve().parent / "fichas_comunidade"
MINIMO_FRASES = 7
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_CAMPOS_GATILHO = {
    "modo",
    "status",
    "quando",
    "quantidade",
    "unidade",
    "data",
    "rotulo_quantidade",
    "filtro",
    "frequencia",
    "dia",
    "hora",
}


def _par(valor: Any, nome: str) -> tuple[str, str]:
    if not (
        isinstance(valor, list) and len(valor) == 2 and all(isinstance(v, str) and v for v in valor)
    ):
        raise ValueError(f"'{nome}' deve ser [padrão, rótulo].")
    return (valor[0], valor[1])


def ficha_do_json(
    dados: dict[str, Any], ids_existentes: set[str] | None = None
) -> tuple[Ficha, list[str]]:
    """Valida o JSON e devolve ``(Ficha, frases)``. ``ValueError`` explica o problema."""
    from .modelos_prontos import AREAS

    if not isinstance(dados, dict):
        raise ValueError("A ficha precisa ser um objeto JSON.")
    ficha_id = str(dados.get("id") or "")
    if not _ID.match(ficha_id) or len(ficha_id) > 60:
        raise ValueError("'id' em minúsculas com hífens (ex.: aniversario-pet).")
    if ids_existentes and ficha_id in ids_existentes:
        raise ValueError(f"Já existe um modelo com id '{ficha_id}'.")
    if dados.get("area") not in AREAS:
        raise ValueError(f"'area' deve ser uma de: {', '.join(AREAS)}.")
    for campo in ("titulo", "descricao", "mensagem"):
        if not str(dados.get(campo) or "").strip():
            raise ValueError(f"Preencha '{campo}'.")
    gatilho_bruto = dados.get("gatilho") or {}
    if not isinstance(gatilho_bruto, dict) or gatilho_bruto.get("modo") not in {
        "novo",
        "alterado",
        "prazo",
        "agenda",
    }:
        raise ValueError("'gatilho.modo' deve ser novo, alterado, prazo ou agenda.")
    desconhecidos = set(gatilho_bruto) - _CAMPOS_GATILHO
    if desconhecidos:
        raise ValueError(f"Campos desconhecidos no gatilho: {', '.join(sorted(desconhecidos))}.")
    gatilho = Gatilho(
        **{
            chave: _par(valor, f"gatilho.{chave}") if chave in {"data", "filtro"} else valor
            for chave, valor in gatilho_bruto.items()
        }
    )
    if gatilho.modo == "alterado" and not gatilho.status:
        raise ValueError("Gatilho 'alterado' precisa do 'status' que dispara.")
    colunas = []
    for coluna in dados.get("colunas") or []:
        if not (
            isinstance(coluna, list) and len(coluna) == 3 and str(coluna[0]).startswith("coluna_")
        ):
            raise ValueError('Cada coluna: ["coluna_algo", "Rótulo", "padrão"].')
        colunas.append(tuple(str(c) for c in coluna))
    whatsapp = dados.get("whatsapp")
    if whatsapp is not None:
        if not (
            isinstance(whatsapp, list) and len(whatsapp) == 4 and isinstance(whatsapp[3], list)
        ):
            raise ValueError("'whatsapp' = [nome_do_template, categoria, corpo, [variáveis]].")
        if str(whatsapp[1]) not in {"UTILITY", "MARKETING"}:
            raise ValueError("Categoria do template: UTILITY ou MARKETING.")
        whatsapp = (
            str(whatsapp[0]),
            str(whatsapp[1]),
            str(whatsapp[2]),
            [str(v) for v in whatsapp[3]],
        )
    frases = [str(f).strip() for f in dados.get("frases") or [] if str(f).strip()]
    if len(set(frases)) < MINIMO_FRASES:
        raise ValueError(
            f"Escreva pelo menos {MINIMO_FRASES} frases diferentes de como alguém pediria isso."
        )
    ficha = Ficha(
        ficha_id,
        dados["area"],
        str(dados["titulo"]),
        str(dados["descricao"]),
        _par(dados.get("tabela"), "tabela"),
        gatilho,
        publico=str(dados.get("publico") or "cliente"),
        contato=str(dados.get("contato") or "direto"),
        colunas=colunas,  # type: ignore[arg-type]
        assunto=str(dados.get("assunto") or ""),
        mensagem=str(dados["mensagem"]),
        whatsapp=whatsapp,  # type: ignore[arg-type]
        link=str(dados.get("link") or ""),
        janela=str(dados.get("janela") or ""),
        loja=bool(dados.get("loja")),
        passo=str(dados.get("passo") or ""),
    )
    if ficha.publico not in {"cliente", "equipe"} or ficha.contato not in {"direto", "cliente"}:
        raise ValueError("'publico': cliente|equipe; 'contato': direto|cliente.")
    modelos, montadores, _ = compilar([ficha])
    for modelo in modelos:
        montador, canal = montadores[modelo["id"]]
        padroes = {p["nome"]: p["padrao"] or "x" for p in modelo["parametros"]}
        montador(padroes, canal)  # monta o grafo de verdade: erro aqui = ficha inválida
    return ficha, frases


def carregar(
    pasta: Path = PASTA, ids_existentes: set[str] | None = None
) -> tuple[list[Ficha], dict[str, list[str]]]:
    fichas: list[Ficha] = []
    frases: dict[str, list[str]] = {}
    vistos = set(ids_existentes or set())
    for arquivo in sorted(pasta.glob("*.json")) if pasta.is_dir() else []:
        try:
            ficha, exemplos = ficha_do_json(json.loads(arquivo.read_text(encoding="utf-8")), vistos)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{arquivo.name}: {exc}") from exc
        vistos.add(ficha.id)
        fichas.append(ficha)
        frases[ficha.id] = exemplos
    return fichas, frases


def main(argv: list[str] | None = None) -> int:
    argumentos = list(sys.argv[1:] if argv is None else argv)
    if not argumentos or argumentos[0] != "validar":
        print("uso: python -m app.comunidade validar [arquivo.json ...]")
        return 2
    from .modelos_fichas import FICHAS

    existentes = {f.id for f in FICHAS}
    arquivos = [Path(a) for a in argumentos[1:]] or sorted(PASTA.glob("*.json"))
    falhas = 0
    for arquivo in arquivos:
        try:
            ficha, frases = ficha_do_json(
                json.loads(arquivo.read_text(encoding="utf-8")), existentes
            )
            existentes.add(ficha.id)
            print(f"ok  {arquivo.name}: '{ficha.titulo}' com {len(frases)} frases")
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            falhas += 1
            print(f"ERRO {arquivo.name}: {exc}")
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
