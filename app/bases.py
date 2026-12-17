"""Minhas bases: o banco de dados de quem ainda não tem banco de dados.

Cada empresa ganha um arquivo SQLite próprio em ``PASTA_DADOS/bases/<empresa>.db``. As
tabelas criadas pela tela são tabelas de verdade (``id``, colunas, ``criado_em`` e
``atualizado_em``), e o arquivo é registrado sozinho como uma credencial do tipo ``banco``:
gatilhos, modelos e o nó "Banco de dados" já enxergam tudo, sem nenhuma configuração.

Decisões que o resto do módulo respeita:

- nada digitado se perde: valor que não combina com o tipo (CNPJ errado, data torta) é
  guardado como veio e aparece marcado "para conferir";
- o nome técnico da coluna nunca muda (só o rótulo), para não quebrar fluxo que a usa;
- toda mudança em massa guarda antes uma foto da tabela (``_capivara_etapas``), que a tela
  mostra como histórico e permite desfazer;
- uma cópia do arquivo por dia em ``bases/copias/<empresa>/`` (as últimas ``COPIAS``).
"""

from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import re
import sqlite3
import threading
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from . import db, edicao, saas
from .bancos import citar
from .capivara import texto, validacao
from .config import PASTA_DADOS
from .gatilhos import _fuso, agora_local

PASTA = PASTA_DADOS / "bases"
PASTA_COPIAS = PASTA / "copias"
CREDENCIAL = "Minhas bases"
COPIAS = 14
ETAPAS = 20
LIMITE_LINHAS = 50_000
LIMITE_COLUNAS = 60
LIMITE_ARQUIVO = 10 * 1024 * 1024
POR_PAGINA = 100
# Edição community e plano Grátis: dá para usar de verdade, com teto. Sem planilha nos dois
# sentidos, porque baixar, apagar e importar de novo contornaria o limite de linhas.
GRATIS_TABELAS = 3
GRATIS_LINHAS = 1_000
RESERVADAS = {"id", "criado_em", "atualizado_em"}

_trava = threading.RLock()

TIPOS: dict[str, dict[str, str]] = {
    "texto": {"nome": "Texto", "icone": "Aa", "sql": "TEXT"},
    "numero": {"nome": "Número", "icone": "123", "sql": "NUMERIC"},
    "dinheiro": {"nome": "Dinheiro", "icone": "R$", "sql": "NUMERIC"},
    "data": {"nome": "Data", "icone": "31", "sql": "TEXT"},
    "telefone": {"nome": "Telefone", "icone": "Tel", "sql": "TEXT"},
    "email": {"nome": "E-mail", "icone": "@", "sql": "TEXT"},
    "documento": {"nome": "CPF ou CNPJ", "icone": "ID", "sql": "TEXT"},
    "cep": {"nome": "CEP", "icone": "CEP", "sql": "TEXT"},
    "sim_nao": {"nome": "Sim ou não", "icone": "✓", "sql": "TEXT"},
    "lista": {"nome": "Lista de opções", "icone": "☰", "sql": "TEXT"},
}


class ErroBase(ValueError):
    """Erro de uso: a mensagem vai direto para a tela."""


class SemPermissao(ErroBase):
    """A ação apagaria dados e a pessoa não tem ``bases.apagar``."""


# --------------------------------------------------------------------------- limites


def limites(empresa_id: str | None) -> dict[str, Any]:
    """``tabelas`` (``None`` = sem teto), ``linhas`` por tabela e se pode usar planilha."""
    gratis = edicao.COMMUNITY
    if not gratis and saas.ativo() and empresa_id:
        gratis = saas.nivel_da_empresa(empresa_id) < saas.NIVEL_ESSENCIAL
    if gratis:
        return {"tabelas": GRATIS_TABELAS, "linhas": GRATIS_LINHAS, "excel": False}
    return {"tabelas": None, "linhas": LIMITE_LINHAS, "excel": True}


def _exigir_excel(empresa_id: str | None) -> None:
    if not limites(empresa_id)["excel"]:
        raise saas.LimitePlano("Importar e baixar planilhas faz parte dos planos pagos.")


def _cheia(limite: int) -> saas.LimitePlano:
    quantas = f"{limite:,}".replace(",", ".")
    final = " nesta edição. Os planos pagos têm um limite maior." if limite < LIMITE_LINHAS else "."
    return saas.LimitePlano(f"Cada tabela guarda até {quantas} registros{final}")


# --------------------------------------------------------------------------- linguagem

# assunto -> (palavras que levam a ele, campos sugeridos). O primeiro campo é o principal.
ASSUNTOS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "Clientes": (
        ("cliente", "comprador", "consumidor"),
        ("Nome", "Telefone", "E-mail", "CPF ou CNPJ", "Aniversário", "Cidade", "Observações"),
    ),
    "Fornecedores": (
        ("fornecedor", "parceiro", "distribuidor"),
        ("Nome", "CNPJ", "Telefone", "E-mail", "Endereço", "O que fornece", "Prazo de entrega"),
    ),
    "Produtos": (
        ("produto", "estoque", "mercadoria", "item", "peca", "material"),
        ("Nome", "Código", "Preço", "Custo", "Quantidade", "Estoque mínimo", "Categoria"),
    ),
    "Contas a receber": (
        ("receber", "cobranca", "fatura", "boleto", "mensalidade"),
        ("Cliente", "Valor", "Vencimento", "Situação", "Telefone", "E-mail"),
    ),
    "Contas a pagar": (
        ("pagar", "despesa", "gasto"),
        ("Descrição", "Fornecedor", "Valor", "Vencimento", "Situação", "Categoria"),
    ),
    "Funcionários": (
        ("funcionario", "colaborador", "equipe", "empregado", "time"),
        ("Nome", "Cargo", "Telefone", "E-mail", "CPF", "Data de admissão", "Aniversário"),
    ),
    "Pedidos": (
        ("pedido", "venda", "encomenda"),
        ("Cliente", "Produto", "Quantidade", "Valor", "Data do pedido", "Situação", "Telefone"),
    ),
    "Agendamentos": (
        ("agenda", "agendamento", "consulta", "horario", "reserva", "visita"),
        ("Cliente", "Telefone", "Serviço", "Data", "Horário", "Situação"),
    ),
    "Contatos": (
        ("contato", "lead", "interessado", "prospect"),
        ("Nome", "Telefone", "E-mail", "Empresa", "Origem", "Situação", "Próximo contato"),
    ),
    "Contratos": (
        ("contrato", "assinatura", "locacao", "aluguel"),
        ("Cliente", "Número", "Valor", "Início", "Vencimento", "Situação", "E-mail"),
    ),
}
_GENERICO = ("Nome", "Telefone", "E-mail", "Data", "Situação", "Observações")

_OPCOES = {
    "Contas a receber": ["Em aberto", "Pago", "Atrasado"],
    "Contas a pagar": ["Em aberto", "Pago", "Atrasado"],
    "Pedidos": ["Novo", "Em preparo", "Enviado", "Entregue"],
    "Agendamentos": ["Marcado", "Confirmado", "Feito", "Cancelado"],
    "Contatos": ["Novo", "Em conversa", "Virou cliente", "Sem interesse"],
    "Contratos": ["Ativo", "Encerrado"],
}

# Palavras que a pessoa digita sem acento ou em minúscula e que devem aparecer bonitas.
_GRAFIA = {
    "cnpj": "CNPJ", "cpf": "CPF", "cep": "CEP", "uf": "UF", "rg": "RG", "pix": "PIX",
    "cpf ou cnpj": "CPF ou CNPJ", "cpf/cnpj": "CPF ou CNPJ", "cnpj/cpf": "CPF ou CNPJ",
    "endereco": "Endereço", "email": "E-mail", "e-mail": "E-mail", "codigo": "Código",
    "preco": "Preço", "situacao": "Situação", "descricao": "Descrição", "numero": "Número",
    "observacao": "Observação", "observacoes": "Observações", "aniversario": "Aniversário",
    "servico": "Serviço", "horario": "Horário", "inicio": "Início", "razao social": "Razão social",
    "funcionarios": "Funcionários", "funcionario": "Funcionário", "veiculos": "Veículos",
    "imoveis": "Imóveis", "orcamentos": "Orçamentos", "servicos": "Serviços",
    "responsavel": "Responsável", "data de admissao": "Data de admissão", "municipio": "Município",
    "historico": "Histórico", "cartao": "Cartão", "credito": "Crédito", "debito": "Débito",
}  # fmt: skip

_PISTAS: tuple[tuple[str, str], ...] = (
    ("email", r"\be ?mail"),
    ("documento", r"\b(cpf|cnpj)\b"),
    ("cep", r"\bcep\b"),
    ("telefone", r"\b(telefone|celular|whatsapp|whats|zap|fone|tel)\b"),
    (
        "data",
        r"\b(data|vencimento|aniversario|nascimento|admissao|validade|inicio|fim|termino|"
        r"proximo contato)\b",
    ),
    (
        "dinheiro",
        r"\b(preco|valor|custo|salario|total|desconto|frete|mensalidade|saldo|limite|comissao)\b",
    ),
    ("numero", r"\b(quantidade|qtd|qtde|estoque|idade|peso|parcelas|prazo)\b"),
    ("sim_nao", r"^(ativo|ativa|pago|paga|entregue|confirmado|aceita\b.*|recebe\b.*)$"),
    ("lista", r"\b(situacao|status|etapa)\b"),
)

_ENCHIMENTO = re.compile(
    r"^(?:(?:eu|quero|queria|gostaria|preciso|vou|salvar|guardar|armazenar|cadastrar|criar|"
    r"controlar|organizar|registrar|de|da|do|dos|das|o|a|os|as|um|uma|meu|minha|meus|minhas|"
    r"nosso|nossa|nossos|nossas|lista|tabela|cadastro|base|dados|planilha)\s+)+",
    re.IGNORECASE,
)


def _chave(valor: Any) -> str:
    """Minúsculas, sem acento e com espaços simples: a forma usada para comparar."""
    return " ".join(texto.remover_acentos(str(valor or "")).lower().split())


def _rotular(bruto: str) -> str:
    limpo = " ".join(str(bruto or "").replace("_", " ").split()).strip(" .;:,-")[:60]
    if not limpo:
        return ""
    pronto = _GRAFIA.get(_chave(limpo)) if limpo.lower() == _chave(limpo) else None
    return pronto or _GRAFIA.get(limpo.lower()) or limpo[0].upper() + limpo[1:]


def nome_tecnico(rotulo: str, usados: set[str] | None = None) -> str:
    """``"Razão social"`` → ``razao_social`` (válido como tabela/coluna e sem repetir)."""
    base = re.sub(r"[^a-z0-9]+", "_", _chave(rotulo)).strip("_")[:48] or "campo"
    if base[0].isdigit():
        base = f"c_{base}"
    if base in RESERVADAS:
        base = {"id": "codigo"}.get(base, f"{base}_informado")
    nome, numero = base, 2
    while nome in (usados or set()):
        nome, numero = f"{base}_{numero}", numero + 1
    return nome


def no_singular(rotulo: str) -> str:
    """Singular aproximado do nome da tabela, só para os textos da tela."""
    palavras = rotulo.split()
    if not palavras:
        return "registro"
    p = palavras[0].lower()
    regras = (
        ("ções", "ção"), ("sões", "são"), ("ões", "ão"), ("ães", "ão"), ("ais", "al"),
        ("éis", "el"), ("óis", "ol"), ("ens", "em"), ("ores", "or"), ("eres", "er"),
        ("zes", "z"), ("ses", "s"), ("s", ""),
    )  # fmt: skip
    for fim, troca in regras:
        if p.endswith(fim) and len(p) > len(fim) + 1:
            p = p[: -len(fim)] + troca
            break
    return " ".join([p, *palavras[1:]])


def adivinhar_tipo(rotulo: str) -> str:
    nome = _chave(rotulo).replace("-", " ")
    for tipo, padrao in _PISTAS:
        if re.search(padrao, nome):
            return tipo
    return "texto"


def _assunto(rotulo: str) -> str | None:
    nome = _chave(rotulo)
    for assunto, (palavras, _) in ASSUNTOS.items():
        if any(re.search(rf"\b{palavra}", nome) for palavra in palavras):
            return assunto
    return None


def _coluna(rotulo: str, usados: set[str], assunto: str | None = None) -> dict[str, Any]:
    bonito = _rotular(rotulo)
    tipo = adivinhar_tipo(bonito)
    nome = nome_tecnico(bonito, usados)
    usados.add(nome)
    coluna: dict[str, Any] = {"nome": nome, "rotulo": bonito, "tipo": tipo}
    if tipo == "lista":
        coluna["opcoes"] = list(_OPCOES.get(assunto or "", ["Novo", "Em andamento", "Concluído"]))
    return coluna


def entender_assunto(frase: str) -> dict[str, Any]:
    """Resposta de "O que você quer salvar?" → nome da tabela e campos sugeridos."""
    limpo = " ".join(str(frase or "").split()).strip(" .!?")
    rotulo = _rotular(_ENCHIMENTO.sub("", f"{limpo} ").strip() or limpo)
    if not rotulo:
        raise ErroBase("Conte o que você quer salvar. Ex.: fornecedores.")
    assunto = _assunto(rotulo)
    campos = ASSUNTOS[assunto][1] if assunto else _GENERICO
    usados: set[str] = set()
    return {
        "rotulo": rotulo,
        "nome": nome_tecnico(rotulo),
        "singular": no_singular(rotulo),
        "assunto": assunto,
        "sugestoes": [_coluna(campo, usados, assunto) for campo in campos],
    }


def entender_campos(frase: str, assunto: str | None = None) -> list[dict[str, Any]]:
    """``"nome, endereco, telefone e cnpj, etc..."`` → colunas com tipo adivinhado."""
    partes = re.split(r"[,;\n\t]+|\s+e\s+(?=\S+(?:\s+\S+){0,2}\s*(?:[,;\n]|$))", str(frase or ""))
    usados: set[str] = set()
    vistos: set[str] = set()
    colunas = []
    for parte in partes:
        rotulo = _rotular(re.sub(r"^\s*e\s+", "", parte))
        chave = _chave(rotulo)
        if not rotulo or chave in vistos or re.fullmatch(r"etc\W*", chave):
            continue
        vistos.add(chave)
        colunas.append(_coluna(rotulo, usados, _assunto(assunto or "")))
    return colunas[:LIMITE_COLUNAS]


# --------------------------------------------------------------------------- valores


def _cnpj_valido(valor: str) -> bool:
    """CNPJ numérico ou alfanumérico (letras nas 12 primeiras posições, desde jul/2026)."""
    limpo = re.sub(r"[^0-9A-Z]", "", valor.upper())
    if not re.fullmatch(r"[0-9A-Z]{12}\d{2}", limpo) or len(set(limpo)) == 1:
        return False
    for tamanho in (12, 13):
        pesos = [(tamanho - 1 - i) % 8 + 2 for i in range(tamanho)]
        resto = sum((ord(c) - 48) * p for c, p in zip(limpo, pesos, strict=False)) % 11
        if int(limpo[tamanho]) != (0 if resto < 2 else 11 - resto):
            return False
    return True


def _numero(valor: Any) -> int | float:
    if isinstance(valor, bool):
        raise ValueError
    if isinstance(valor, (int, float)):
        numero = float(valor)
    else:
        bruto = str(valor).replace("R$", "").replace("\xa0", "").replace(" ", "")
        if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", bruto):  # 1.234 no Brasil é mil
            bruto = bruto.replace(".", "")
        elif "," in bruto:
            bruto = bruto.replace(".", "").replace(",", ".")
        if not re.fullmatch(r"-?\d+(\.\d+)?", bruto):
            raise ValueError
        numero = float(bruto)
    return int(numero) if numero.is_integer() and abs(numero) < 1e15 else round(numero, 6)


def _data(valor: Any) -> str:
    if isinstance(valor, datetime):
        return valor.date().isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    bruto = str(valor).strip()
    achado = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})", bruto)
    if achado:
        dia, mes, ano = (int(parte) for parte in achado.groups())
        if ano < 100:
            ano += 2000 if ano < 50 else 1900
        return date(ano, mes, dia).isoformat()
    if re.match(r"\d{4}-\d{2}-\d{2}", bruto):
        return date.fromisoformat(bruto[:10]).isoformat()
    raise ValueError


def _arrumar(coluna: dict[str, Any], valor: Any) -> Any:
    """Devolve o valor no formato da coluna; levanta ``ValueError`` se não combinar."""
    tipo = coluna["tipo"]
    if tipo in ("numero", "dinheiro"):
        return _numero(valor)
    if tipo == "data":
        return _data(valor)
    bruto = str(valor).strip()
    if tipo == "telefone":
        if not validacao.validar_telefone_br(bruto):
            raise ValueError
        return validacao.formatar_telefone_br(bruto)
    if tipo == "email":
        if not validacao.validar_email(bruto):
            raise ValueError
        return bruto.lower()
    if tipo == "documento":
        limpo = re.sub(r"[^0-9A-Z]", "", bruto.upper())
        # planilha que tratou o documento como número come os zeros da esquerda
        if isinstance(valor, (int, float)) or bruto.isdigit():
            limpo = limpo.zfill(11 if len(limpo) <= 11 else 14)
        if len(limpo) == 11 and limpo.isdigit() and validacao.validar_cpf(limpo):
            return validacao.formatar_cpf(limpo)
        if _cnpj_valido(limpo):
            return f"{limpo[:2]}.{limpo[2:5]}.{limpo[5:8]}/{limpo[8:12]}-{limpo[12:]}"
        raise ValueError
    if tipo == "cep":
        digitos = re.sub(r"\D", "", bruto)
        digitos = digitos.zfill(8) if bruto.isdigit() and len(digitos) == 7 else digitos
        if len(digitos) != 8:
            raise ValueError
        return f"{digitos[:5]}-{digitos[5:]}"
    if tipo == "sim_nao":
        chave = _chave(bruto)
        if chave in {"sim", "s", "x", "1", "true", "verdadeiro", "ok"}:
            return "sim"
        if chave in {"nao", "n", "0", "false", "falso"}:
            return "não"
        raise ValueError
    if tipo == "lista":
        for opcao in coluna.get("opcoes") or []:
            if _chave(opcao) == _chave(bruto):
                return opcao
        raise ValueError
    return bruto


def guardar(coluna: dict[str, Any], valor: Any) -> Any:
    """Valor que vai para o banco: no formato certo ou, se não der, do jeito que veio."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    try:
        return _arrumar(coluna, valor)
    except (ValueError, OverflowError):
        if isinstance(valor, (datetime, date)):
            return valor.isoformat()
        return valor if isinstance(valor, (int, float)) else str(valor).strip()


_MOTIVOS = {
    "numero": "não parece um número",
    "dinheiro": "não parece um valor em reais",
    "data": "não é uma data válida (use dia/mês/ano)",
    "telefone": "falta DDD ou algum dígito",
    "email": "não parece um e-mail",
    "documento": "o dígito não confere",
    "cep": "precisa ter 8 números",
    "sim_nao": "use sim ou não",
    "lista": "não está nas opções da coluna",
}


def problema(coluna: dict[str, Any], valor: Any) -> str | None:
    if valor in (None, "") or coluna["tipo"] == "texto":
        return None
    try:
        _arrumar(coluna, valor)
    except (ValueError, OverflowError):
        return _MOTIVOS[coluna["tipo"]]
    return None


# --------------------------------------------------------------------------- arquivo do cliente


def _dono(empresa_id: str | None) -> str:
    dono = re.sub(r"[^A-Za-z0-9_-]", "", str(empresa_id or "")) or "principal"
    return dono


def caminho(empresa_id: str | None) -> Path:
    return PASTA / f"{_dono(empresa_id)}.db"


def nome_credencial(empresa_id: str | None) -> str:
    # o nome da credencial é único no Cloud inteiro: com várias empresas, leva o código dela
    return f"{CREDENCIAL} ({_dono(empresa_id)[:12]})" if empresa_id else CREDENCIAL


def garantir_credencial(empresa_id: str | None) -> str:
    """Registra (ou conserta) a conexão que os fluxos usam para ler estas tabelas."""
    nome = nome_credencial(empresa_id)
    dados = {"tipo": "sqlite", "arquivo": str(caminho(empresa_id).relative_to(PASTA_DADOS))}
    atual = db.obter_credencial(nome, mascarar_dados=False)
    if not atual:
        db.criar_credencial(nome, "banco", dados, empresa_id=empresa_id)
    elif atual["dados"] != dados:
        raise ErroBase(
            f"Já existe uma credencial chamada '{nome}' para outra coisa. "
            "Apague-a em Credenciais para usar as suas bases nos fluxos."
        )
    return nome


_ESQUEMA = """
CREATE TABLE IF NOT EXISTS _capivara_tabelas (
    nome TEXT PRIMARY KEY, rotulo TEXT NOT NULL, colunas TEXT NOT NULL, criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS _capivara_etapas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tabela TEXT NOT NULL, descricao TEXT NOT NULL,
    autor TEXT NOT NULL DEFAULT '', quando TEXT NOT NULL, linhas INTEGER NOT NULL,
    foto BLOB NOT NULL
);
"""


@contextmanager
def _abrir(empresa_id: str | None, *, escrever: bool = False) -> Iterator[sqlite3.Connection]:
    PASTA.mkdir(parents=True, exist_ok=True)
    with _trava:
        if escrever:
            _copia_do_dia(empresa_id)
        conexao = sqlite3.connect(caminho(empresa_id), timeout=10)
        conexao.row_factory = sqlite3.Row
        conexao.create_function("chave", 1, _chave, deterministic=True)
        try:
            conexao.executescript(_ESQUEMA)
            if escrever:
                conexao.execute("BEGIN IMMEDIATE")
            yield conexao
            conexao.commit()
        except BaseException:
            conexao.rollback()
            raise
        finally:
            conexao.close()


def _copiar(empresa_id: str | None, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    origem = sqlite3.connect(caminho(empresa_id), timeout=10)
    copia = sqlite3.connect(destino)
    try:
        origem.backup(copia)
    finally:
        copia.close()
        origem.close()


def _copias(empresa_id: str | None) -> list[Path]:
    return sorted((PASTA_COPIAS / _dono(empresa_id)).glob("*.db"), reverse=True)


def _copia_do_dia(empresa_id: str | None) -> None:
    """Antes da primeira mudança do dia, guarda o arquivo como estava."""
    if not caminho(empresa_id).exists():
        return
    destino = PASTA_COPIAS / _dono(empresa_id) / f"{agora_local():%Y-%m-%d}.db"
    if destino.exists():
        return
    _copiar(empresa_id, destino)
    for antiga in _copias(empresa_id)[COPIAS:]:
        antiga.unlink(missing_ok=True)


def copiar_agora(empresa_id: str | None) -> dict[str, Any]:
    with _abrir(empresa_id):
        pass
    with _trava:
        _copiar(empresa_id, PASTA_COPIAS / _dono(empresa_id) / f"{agora_local():%Y-%m-%d}.db")
    return situacao_copias(empresa_id)


def situacao_copias(empresa_id: str | None) -> dict[str, Any]:
    copias = _copias(empresa_id)
    ultima = copias[0].stat().st_mtime if copias else None
    return {
        "total": len(copias),
        "ultima": datetime.fromtimestamp(ultima, UTC).isoformat(timespec="seconds")
        if ultima
        else None,
        "pasta": str(PASTA_COPIAS / _dono(empresa_id)),
        # o envio para o servidor da Capivara ainda não existe: a tela diz isso com clareza
        "nuvem": False,
    }


# --------------------------------------------------------------------------- tabelas


def _agora() -> str:
    return agora_local().strftime("%Y-%m-%d %H:%M:%S")


def _meta(conexao: sqlite3.Connection, nome: str) -> dict[str, Any]:
    linha = conexao.execute(
        "SELECT * FROM _capivara_tabelas WHERE nome = ?", (str(nome),)
    ).fetchone()
    if not linha:
        raise ErroBase("Esta tabela não existe mais.")
    return {**dict(linha), "colunas": json.loads(linha["colunas"])}


def _salvar_colunas(conexao: sqlite3.Connection, tabela: dict[str, Any]) -> None:
    conexao.execute(
        "UPDATE _capivara_tabelas SET colunas = ? WHERE nome = ?",
        (json.dumps(tabela["colunas"], ensure_ascii=False), tabela["nome"]),
    )


def _q(nome: str) -> str:
    return citar(nome, "sqlite")


def _limpar_colunas(colunas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    usados: set[str] = set()
    limpas = []
    for coluna in colunas:
        rotulo = _rotular(coluna.get("rotulo", ""))
        if not rotulo:
            continue
        limpas.append(_nova_coluna(rotulo, coluna.get("tipo"), coluna.get("opcoes"), usados))
        limpas[-1]["origem"] = str(coluna.get("origem") or rotulo)
    return limpas


def _nova_coluna(
    rotulo: str, tipo: str | None, opcoes: list[str] | None, usados: set[str]
) -> dict[str, Any]:
    tipo = tipo or adivinhar_tipo(rotulo)
    if tipo not in TIPOS:
        raise ErroBase(f"Tipo de coluna desconhecido: {tipo}.")
    nome = nome_tecnico(rotulo, usados)
    usados.add(nome)
    coluna: dict[str, Any] = {"nome": nome, "rotulo": rotulo, "tipo": tipo}
    if tipo == "lista":
        coluna["opcoes"] = _limpar_opcoes(opcoes)
    return coluna


def _limpar_opcoes(opcoes: list[str] | None) -> list[str]:
    unicas = {_chave(o): " ".join(str(o).split())[:60] for o in reversed(opcoes or []) if _chave(o)}
    if not unicas:
        raise ErroBase("Escreva as opções da lista. Ex.: Em aberto, Pago.")
    return list(reversed(unicas.values()))


def criar(
    empresa_id: str | None,
    rotulo: str,
    colunas: list[dict[str, Any]],
    *,
    arquivo: dict[str, str] | None = None,
    autor: str = "",
) -> dict[str, Any]:
    rotulo = _rotular(rotulo)
    if not rotulo:
        raise ErroBase("Dê um nome para a tabela.")
    limpas = _limpar_colunas(colunas)
    if not limpas:
        raise ErroBase("Escolha pelo menos uma informação para guardar.")
    if len(limpas) > LIMITE_COLUNAS:
        raise ErroBase(f"Uma tabela pode ter até {LIMITE_COLUNAS} colunas.")
    if arquivo:
        _exigir_excel(empresa_id)
    teto = limites(empresa_id)
    origens = [c.pop("origem") for c in limpas]
    conteudo = ler_arquivo(arquivo) if arquivo else None
    credencial = garantir_credencial(empresa_id)
    with _abrir(empresa_id, escrever=True) as conexao:
        existentes = {
            linha["name"] for linha in conexao.execute("SELECT name FROM sqlite_master")
        }
        rotulos = conexao.execute("SELECT rotulo FROM _capivara_tabelas").fetchall()
        if teto["tabelas"] is not None and len(rotulos) >= teto["tabelas"]:
            raise saas.LimitePlano(
                f"Você já usa as {teto['tabelas']} tabelas desta edição. Os planos pagos não têm "
                "limite de tabelas."
            )
        for linha in rotulos:
            if _chave(linha["rotulo"]) == _chave(rotulo):
                raise ErroBase(f"Você já tem uma tabela chamada {linha['rotulo']}.")
        nome = nome_tecnico(rotulo, existentes)
        # hora do Cloud (CAPIVARA_CLOUD_FUSO), também quando quem grava é um fluxo por SQL
        desvio = int(datetime.now(UTC).astimezone(_fuso()).utcoffset().total_seconds() // 60)
        agora_sql = f"strftime('%Y-%m-%d %H:%M:%f', 'now', '{desvio} minutes')"
        definicao = ", ".join(f"{_q(c['nome'])} {TIPOS[c['tipo']]['sql']}" for c in limpas)
        conexao.execute(
            f"CREATE TABLE {_q(nome)} (id INTEGER PRIMARY KEY AUTOINCREMENT, {definicao}, "
            f"criado_em TEXT DEFAULT ({agora_sql}), atualizado_em TEXT DEFAULT ({agora_sql}))"
        )
        conexao.execute(
            f"CREATE TRIGGER {_q(f'_capivara_{nome}_mudou')} AFTER UPDATE ON {_q(nome)} "
            "WHEN NEW.atualizado_em IS OLD.atualizado_em BEGIN "
            f"UPDATE {_q(nome)} SET atualizado_em = {agora_sql} WHERE id = NEW.id; END"
        )
        conexao.execute(
            "INSERT INTO _capivara_tabelas (nome, rotulo, colunas, criado_em) VALUES (?, ?, ?, ?)",
            (nome, rotulo, json.dumps(limpas, ensure_ascii=False), _agora()),
        )
        _garantir_teto(conexao, nome, teto["linhas"])
        importadas = 0
        if conteudo:
            _, linhas = conteudo
            mapa = {origem: c for origem, c in zip(origens, limpas, strict=True)}
            importadas = _inserir(
                conexao,
                teto["linhas"],
                nome,
                limpas,
                [{c["nome"]: linha.get(o) for o, c in mapa.items()} for linha in linhas],
            )
    return {
        "nome": nome, "rotulo": rotulo, "colunas": limpas, "importadas": importadas,
        "credencial": credencial, "autor": autor,
    }  # fmt: skip


def _total(conexao: sqlite3.Connection, nome: str) -> int:
    return conexao.execute(f"SELECT COUNT(*) FROM {_q(nome)}").fetchone()[0]


def _garantir_teto(conexao: sqlite3.Connection, nome: str, limite: int) -> None:
    """O limite de linhas vale também para o que entra por SQL, direto de um fluxo."""
    gatilho = f"_capivara_{nome}_teto"
    atual = conexao.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?", (gatilho,)
    ).fetchone()
    condicao = f">= {int(limite)} "
    if atual and condicao in atual[0]:
        return
    conexao.execute(f"DROP TRIGGER IF EXISTS {_q(gatilho)}")
    conexao.execute(
        f"CREATE TRIGGER {_q(gatilho)} BEFORE INSERT ON {_q(nome)} "
        f"WHEN (SELECT COUNT(*) FROM {_q(nome)}) {condicao}"
        f"BEGIN SELECT RAISE(ABORT, 'Limite de {int(limite)} registros por tabela atingido.'); END"
    )


def _inserir(
    conexao: sqlite3.Connection,
    limite: int,
    nome: str,
    colunas: list[dict[str, Any]],
    linhas: list[dict[str, Any]],
) -> int:
    prontas = [[guardar(c, linha.get(c["nome"])) for c in colunas] for linha in linhas]
    prontas = [valores for valores in prontas if any(v is not None for v in valores)]
    if _total(conexao, nome) + len(prontas) > limite:
        raise _cheia(limite)
    nomes = ", ".join(_q(c["nome"]) for c in colunas)
    marcas = ", ".join("?" for _ in colunas)
    conexao.executemany(f"INSERT INTO {_q(nome)} ({nomes}) VALUES ({marcas})", prontas)
    return len(prontas)


def fluxos_que_usam(empresa_id: str | None, tabela: str) -> list[dict[str, Any]]:
    credencial = nome_credencial(empresa_id)
    achados = []
    for workflow in db.listar_workflows(empresa_id):
        grafo = workflow.get("grafo") or {}
        nos = grafo.get("drawflow", {}).get("Home", {}).get("data", {}).values()
        for no in nos:
            config = (no.get("data") or {}).get("config") or {}
            if config.get("credencial") != credencial:
                continue
            sql = str(config.get("sql") or "")
            if config.get("tabela") == tabela or re.search(rf"\b{re.escape(tabela)}\b", sql):
                achados.append(
                    {
                        "id": workflow["id"],
                        "nome": workflow["nome"],
                        "ativo": bool(workflow["ativo"]),
                    }
                )
                break
    return achados


def listar(empresa_id: str | None) -> dict[str, Any]:
    teto = limites(empresa_id)
    if not caminho(empresa_id).exists():
        return {"tabelas": [], "copias": situacao_copias(empresa_id), "credencial": None,
                "limites": teto}  # fmt: skip
    with _abrir(empresa_id) as conexao:
        tabelas = []
        registradas = conexao.execute("SELECT * FROM _capivara_tabelas ORDER BY chave(rotulo)")
        for linha in registradas.fetchall():
            _garantir_teto(conexao, linha["nome"], teto["linhas"])  # o plano pode ter mudado
            colunas = json.loads(linha["colunas"])
            mudou = conexao.execute(
                f"SELECT COUNT(*), MAX(atualizado_em) FROM {_q(linha['nome'])}"
            ).fetchone()
            tabelas.append(
                {
                    "nome": linha["nome"],
                    "rotulo": linha["rotulo"],
                    "singular": no_singular(linha["rotulo"]),
                    "colunas": colunas,
                    "linhas": mudou[0],
                    "atualizado_em": mudou[1] or linha["criado_em"],
                }
            )
    for tabela in tabelas:
        tabela["fluxos"] = fluxos_que_usam(empresa_id, tabela["nome"])
    credencial = garantir_credencial(empresa_id) if tabelas else None
    return {"tabelas": tabelas, "copias": situacao_copias(empresa_id), "credencial": credencial,
            "limites": teto}  # fmt: skip


def abrir(
    empresa_id: str | None,
    nome: str,
    *,
    busca: str = "",
    ordem: str = "",
    decrescente: bool = False,
    conferir: bool = False,
    pagina: int = 1,
) -> dict[str, Any]:
    with _abrir(empresa_id) as conexao:
        tabela = _meta(conexao, nome)
        colunas = tabela["colunas"]
        por_nome = {c["nome"]: c for c in colunas}
        total = _total(conexao, nome)
        onde, parametros = "", []
        if busca.strip():
            alvo = _chave(busca).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            partes = [f"chave({_q(c)}) LIKE ? ESCAPE '\\'" for c in por_nome]
            parametros = [f"%{alvo}%"] * len(partes)
            digitos = re.sub(r"\D", "", busca)
            # "11222333000181" acha "11.222.333/0001-81"; "11987654321" acha o telefone
            if len(digitos) >= 4 and not re.search(r"[a-z]", alvo):
                for c in colunas:
                    if c["tipo"] in ("telefone", "documento", "cep"):
                        limpo = _q(c["nome"])
                        for sinal in "()-./ ":
                            limpo = f"REPLACE({limpo}, '{sinal}', '')"
                        partes.append(f"{limpo} LIKE ?")
                        parametros.append(f"%{digitos}%")
            if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", busca.strip()):
                try:
                    dia = _data(busca)
                    partes += [f"{_q(c['nome'])} = ?" for c in colunas if c["tipo"] == "data"]
                    parametros += [dia for c in colunas if c["tipo"] == "data"]
                except ValueError:
                    pass
            onde = " WHERE " + " OR ".join(partes)
        sentido = "DESC" if decrescente else "ASC"
        if ordem in por_nome:
            col = _q(ordem)
            numerica = TIPOS[por_nome[ordem]["tipo"]]["sql"] == "NUMERIC"
            alvo_ordem = col if numerica else f"chave({col})"
            ordenar = f" ORDER BY ({col} IS NULL), {alvo_ordem} {sentido}, id"
        else:
            ordenar = " ORDER BY id DESC"
        todas = conexao.execute(
            f"SELECT * FROM {_q(nome)}{onde}{ordenar}", parametros
        ).fetchall()
        verificar = [c for c in colunas if c["tipo"] != "texto"]
        base_conferir = todas if not onde else conexao.execute(f"SELECT * FROM {_q(nome)}")
        com_problema = {
            linha["id"] for linha in base_conferir
            if any(problema(c, linha[c["nome"]]) for c in verificar)
        }  # fmt: skip
        if conferir:
            todas = [linha for linha in todas if linha["id"] in com_problema]
        pagina = max(1, pagina)
        recorte = todas[(pagina - 1) * POR_PAGINA : pagina * POR_PAGINA]
        etapas = conexao.execute(
            "SELECT id, descricao, autor, quando, linhas FROM _capivara_etapas "
            "WHERE tabela = ? ORDER BY id DESC",
            (nome,),
        ).fetchall()
        linhas = []
        for linha in recorte:
            avisos = {c["nome"]: problema(c, linha[c["nome"]]) for c in verificar}
            linhas.append(
                {
                    "id": linha["id"],
                    "valores": {c: linha[c] for c in por_nome},
                    "avisos": {c: a for c, a in avisos.items() if a},
                }
            )
    return {
        "nome": nome,
        "rotulo": tabela["rotulo"],
        "singular": no_singular(tabela["rotulo"]),
        "colunas": colunas,
        "linhas": linhas,
        "total": total,
        "encontradas": len(todas),
        "pagina": pagina,
        "paginas": max(1, -(-len(todas) // POR_PAGINA)),
        "conferir": len(com_problema),
        "etapas": [dict(e) for e in etapas],
        "fluxos": fluxos_que_usam(empresa_id, nome),
        "credencial": nome_credencial(empresa_id),
        "limites": limites(empresa_id),
    }


# --------------------------------------------------------------------------- histórico


def _fotografar(
    conexao: sqlite3.Connection, tabela: dict[str, Any], descricao: str, autor: str
) -> None:
    linhas = [list(li) for li in conexao.execute(f"SELECT * FROM {_q(tabela['nome'])}")]
    campos = [li["name"] for li in conexao.execute(f"PRAGMA table_info({_q(tabela['nome'])})")]
    foto = json.dumps(
        {"colunas": tabela["colunas"], "campos": campos, "linhas": linhas}, ensure_ascii=False
    )
    conexao.execute(
        "INSERT INTO _capivara_etapas (tabela, descricao, autor, quando, linhas, foto) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (tabela["nome"], descricao, autor, _agora(), len(linhas), zlib.compress(foto.encode())),
    )
    conexao.execute(
        "DELETE FROM _capivara_etapas WHERE tabela = ? AND id NOT IN "
        "(SELECT id FROM _capivara_etapas WHERE tabela = ? ORDER BY id DESC LIMIT ?)",
        (tabela["nome"], tabela["nome"], ETAPAS),
    )


def voltar(
    empresa_id: str | None, nome: str, etapa: int, *, autor: str = "", pode_apagar: bool = True
) -> dict[str, Any]:
    """Deixa a tabela como estava antes da etapa (e guarda a versão atual no histórico)."""
    with _abrir(empresa_id, escrever=True) as conexao:
        tabela = _meta(conexao, nome)
        linha = conexao.execute(
            "SELECT * FROM _capivara_etapas WHERE id = ? AND tabela = ?", (etapa, nome)
        ).fetchone()
        if not linha:
            raise ErroBase("Este ponto do histórico não existe mais.")
        foto = json.loads(zlib.decompress(linha["foto"]))
        if not pode_apagar:
            posicao = foto["campos"].index("id")
            ficam = {li[posicao] for li in foto["linhas"]}
            ids = {li["id"] for li in conexao.execute(f"SELECT id FROM {_q(nome)}")}
            colunas = {c["nome"] for c in tabela["colunas"]} - {c["nome"] for c in foto["colunas"]}
            if ids - ficam or colunas:
                raise SemPermissao(
                    "Voltar a este ponto apagaria linhas ou colunas criadas depois dele. "
                    "Peça a quem tem permissão para apagar."
                )
        _fotografar(conexao, tabela, f"Voltou para antes de: {linha['descricao']}", autor)
        tipos_atuais = {c["nome"]: TIPOS[c["tipo"]]["sql"] for c in tabela["colunas"]}
        antigas = {c["nome"]: c for c in foto["colunas"]}
        atuais = set(tipos_atuais)
        for coluna in antigas.values():
            if tipos_atuais.get(coluna["nome"]) not in (None, TIPOS[coluna["tipo"]]["sql"]):
                _refazer_coluna(conexao, nome, coluna)
        for sobra in atuais - set(antigas):
            conexao.execute(f"ALTER TABLE {_q(nome)} DROP COLUMN {_q(sobra)}")
        for falta in [c for c in antigas if c not in atuais]:
            sql = TIPOS[antigas[falta]["tipo"]]["sql"]
            conexao.execute(f"ALTER TABLE {_q(nome)} ADD COLUMN {_q(falta)} {sql}")
        # o AUTOINCREMENT não volta: id novo nunca repete um que um gatilho já viu
        conexao.execute(f"DELETE FROM {_q(nome)}")
        campos = ", ".join(_q(c) for c in foto["campos"])
        marcas = ", ".join("?" for _ in foto["campos"])
        with _sem_gatilho(conexao, nome, "teto"):
            conexao.executemany(
                f"INSERT INTO {_q(nome)} ({campos}) VALUES ({marcas})", foto["linhas"]
            )
        tabela["colunas"] = foto["colunas"]
        _salvar_colunas(conexao, tabela)
    return {"linhas": len(foto["linhas"])}


# --------------------------------------------------------------------------- linhas


def salvar_linha(
    empresa_id: str | None, nome: str, valores: dict[str, Any], id_linha: int | None = None
) -> dict[str, Any]:
    with _abrir(empresa_id, escrever=True) as conexao:
        tabela = _meta(conexao, nome)
        colunas = [c for c in tabela["colunas"] if c["nome"] in valores]
        if not colunas:
            raise ErroBase("Nada para salvar.")
        prontos = [guardar(c, valores[c["nome"]]) for c in colunas]
        if id_linha is None:
            if all(v is None for v in prontos):
                raise ErroBase("Preencha pelo menos um campo.")
            teto = limites(empresa_id)["linhas"]
            if _total(conexao, nome) >= teto:
                raise _cheia(teto)
            nomes = ", ".join(_q(c["nome"]) for c in colunas)
            marcas = ", ".join("?" for _ in colunas)
            id_linha = conexao.execute(
                f"INSERT INTO {_q(nome)} ({nomes}) VALUES ({marcas})", prontos
            ).lastrowid
        else:
            partes = ", ".join(f"{_q(c['nome'])} = ?" for c in colunas)
            if not conexao.execute(
                f"UPDATE {_q(nome)} SET {partes} WHERE id = ?", [*prontos, id_linha]
            ).rowcount:
                raise ErroBase("Esta linha não existe mais.")
    return {
        "id": id_linha,
        "valores": {c["nome"]: v for c, v in zip(colunas, prontos, strict=True)},
        "avisos": {
            c["nome"]: aviso
            for c, v in zip(colunas, prontos, strict=True)
            if (aviso := problema(c, v))
        },
    }


def apagar_linhas(
    empresa_id: str | None, nome: str, ids: list[int], *, autor: str = ""
) -> dict[str, int]:
    with _abrir(empresa_id, escrever=True) as conexao:
        tabela = _meta(conexao, nome)
        quantas = len(set(ids))
        _fotografar(
            conexao, tabela, f"Apagou {quantas} linha{'s' if quantas != 1 else ''}", autor
        )
        conexao.executemany(f"DELETE FROM {_q(nome)} WHERE id = ?", [(i,) for i in set(ids)])
    return {"apagadas": quantas}


# --------------------------------------------------------------------------- colunas


def criar_coluna(
    empresa_id: str | None,
    nome: str,
    rotulo: str,
    tipo: str | None = None,
    opcoes: list[str] | None = None,
    *,
    autor: str = "",
) -> dict[str, Any]:
    rotulo = _rotular(rotulo)
    if not rotulo:
        raise ErroBase("Dê um nome para a coluna.")
    with _abrir(empresa_id, escrever=True) as conexao:
        tabela = _meta(conexao, nome)
        if len(tabela["colunas"]) >= LIMITE_COLUNAS:
            raise ErroBase(f"Uma tabela pode ter até {LIMITE_COLUNAS} colunas.")
        if any(_chave(c["rotulo"]) == _chave(rotulo) for c in tabela["colunas"]):
            raise ErroBase(f"Já existe uma coluna chamada {rotulo}.")
        coluna = _nova_coluna(rotulo, tipo, opcoes, {c["nome"] for c in tabela["colunas"]})
        _fotografar(conexao, tabela, f"Criou a coluna {rotulo}", autor)
        _adicionar_coluna(conexao, tabela, coluna)
    return coluna


def _adicionar_coluna(
    conexao: sqlite3.Connection, tabela: dict[str, Any], coluna: dict[str, Any]
) -> None:
    sql = TIPOS[coluna["tipo"]]["sql"]
    conexao.execute(f"ALTER TABLE {_q(tabela['nome'])} ADD COLUMN {_q(coluna['nome'])} {sql}")
    tabela["colunas"].append(coluna)
    _salvar_colunas(conexao, tabela)


@contextmanager
def _sem_gatilho(conexao: sqlite3.Connection, nome: str, qual: str) -> Iterator[None]:
    """Suspende um gatilho interno da tabela: ``mudou`` ou ``teto``."""
    gatilho = f"_capivara_{nome}_{qual}"
    linha = conexao.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?", (gatilho,)
    ).fetchone()
    conexao.execute(f"DROP TRIGGER IF EXISTS {_q(gatilho)}")
    yield
    if linha:
        conexao.execute(linha["sql"])


def _refazer_coluna(conexao: sqlite3.Connection, nome: str, coluna: dict[str, Any]) -> None:
    """O SQLite converte o que entra pelo tipo declarado: tipo novo pede coluna nova."""
    conexao.execute(f"ALTER TABLE {_q(nome)} DROP COLUMN {_q(coluna['nome'])}")
    sql = TIPOS[coluna["tipo"]]["sql"]
    conexao.execute(f"ALTER TABLE {_q(nome)} ADD COLUMN {_q(coluna['nome'])} {sql}")


def _achar(tabela: dict[str, Any], coluna: str) -> dict[str, Any]:
    for item in tabela["colunas"]:
        if item["nome"] == coluna:
            return item
    raise ErroBase("Esta coluna não existe mais.")


def mudar_coluna(
    empresa_id: str | None,
    nome: str,
    coluna: str,
    *,
    rotulo: str | None = None,
    tipo: str | None = None,
    opcoes: list[str] | None = None,
    autor: str = "",
) -> dict[str, Any]:
    with _abrir(empresa_id, escrever=True) as conexao:
        tabela = _meta(conexao, nome)
        alvo = _achar(tabela, coluna)
        novo = _rotular(rotulo) if rotulo is not None else alvo["rotulo"]
        if not novo:
            raise ErroBase("Dê um nome para a coluna.")
        if any(c is not alvo and _chave(c["rotulo"]) == _chave(novo) for c in tabela["colunas"]):
            raise ErroBase(f"Já existe uma coluna chamada {novo}.")
        if tipo and tipo not in TIPOS:
            raise ErroBase(f"Tipo de coluna desconhecido: {tipo}.")
        mudou_tipo = bool(tipo and tipo != alvo["tipo"])
        if novo != alvo["rotulo"] or mudou_tipo or opcoes is not None:
            _fotografar(conexao, tabela, f"Mudou a coluna {alvo['rotulo']}", autor)
        alvo["rotulo"] = novo
        if tipo:
            alvo["tipo"] = tipo
        if alvo["tipo"] == "lista":
            if opcoes is None and not alvo.get("opcoes"):
                # sem opções informadas, valem os valores que já estão na coluna
                achados = conexao.execute(
                    f"SELECT DISTINCT {_q(coluna)} AS v FROM {_q(nome)} WHERE {_q(coluna)} "
                    "IS NOT NULL LIMIT 30"
                )
                opcoes = [str(linha["v"]) for linha in achados]
            if opcoes is not None:
                alvo["opcoes"] = _limpar_opcoes(opcoes)
        else:
            alvo.pop("opcoes", None)
        if mudou_tipo:
            valores = [
                (guardar(alvo, linha["v"]), linha["id"])
                for linha in conexao.execute(f"SELECT id, {_q(coluna)} AS v FROM {_q(nome)}")
            ]
            # formato não é dado: mexer em ``atualizado_em`` dispararia "registro alterado"
            with _sem_gatilho(conexao, nome, "mudou"):
                _refazer_coluna(conexao, nome, alvo)
                conexao.executemany(
                    f"UPDATE {_q(nome)} SET {_q(coluna)} = ? WHERE id = ?", valores
                )
        _salvar_colunas(conexao, tabela)
    return alvo


def apagar_coluna(empresa_id: str | None, nome: str, coluna: str, *, autor: str = "") -> None:
    with _abrir(empresa_id, escrever=True) as conexao:
        tabela = _meta(conexao, nome)
        alvo = _achar(tabela, coluna)
        if len(tabela["colunas"]) == 1:
            raise ErroBase("A tabela precisa de pelo menos uma coluna.")
        _fotografar(conexao, tabela, f"Apagou a coluna {alvo['rotulo']}", autor)
        conexao.execute(f"ALTER TABLE {_q(nome)} DROP COLUMN {_q(coluna)}")
        tabela["colunas"].remove(alvo)
        _salvar_colunas(conexao, tabela)


def renomear(empresa_id: str | None, nome: str, rotulo: str) -> dict[str, str]:
    rotulo = _rotular(rotulo)
    if not rotulo:
        raise ErroBase("Dê um nome para a tabela.")
    with _abrir(empresa_id, escrever=True) as conexao:
        _meta(conexao, nome)
        for linha in conexao.execute("SELECT * FROM _capivara_tabelas WHERE nome <> ?", (nome,)):
            if _chave(linha["rotulo"]) == _chave(rotulo):
                raise ErroBase(f"Você já tem uma tabela chamada {linha['rotulo']}.")
        conexao.execute(
            "UPDATE _capivara_tabelas SET rotulo = ? WHERE nome = ?", (rotulo, nome)
        )
    return {"nome": nome, "rotulo": rotulo}


def apagar(empresa_id: str | None, nome: str) -> None:
    """Apaga a tabela. O arquivo inteiro é copiado antes, com data e hora no nome."""
    with _trava:
        with _abrir(empresa_id) as conexao:
            _meta(conexao, nome)
        carimbo = f"{agora_local():%Y-%m-%d-%H%M%S}-antes-de-apagar-{nome}.db"
        _copiar(empresa_id, PASTA_COPIAS / _dono(empresa_id) / carimbo)
        with _abrir(empresa_id, escrever=True) as conexao:
            conexao.execute(f"DROP TABLE {_q(nome)}")
            conexao.execute("DELETE FROM _capivara_tabelas WHERE nome = ?", (nome,))
            conexao.execute("DELETE FROM _capivara_etapas WHERE tabela = ?", (nome,))


# --------------------------------------------------------------------------- tratamentos

Linhas = list[dict[str, Any]]


def _t_espacos(colunas: list[dict[str, Any]], _: dict[str, Any]) -> Callable[[Any], Any]:
    return lambda v: (" ".join(v.split()) or None) if isinstance(v, str) else v


def _t_maiusculas(colunas: list[dict[str, Any]], opcoes: dict[str, Any]) -> Callable[[Any], Any]:
    modo = str(opcoes.get("modo") or "nome")
    funcao = {"nome": texto.capitalizar_nome, "tudo": str.upper, "nada": str.lower}.get(modo)
    if not funcao:
        raise ErroBase("Escolha como as letras devem ficar.")
    return lambda v: funcao(v) if isinstance(v, str) else v


def _t_substituir(colunas: list[dict[str, Any]], opcoes: dict[str, Any]) -> Callable[[Any], Any]:
    de, para = str(opcoes.get("de") or ""), str(opcoes.get("para") or "")
    if not de:
        raise ErroBase("Escreva o que deve ser trocado.")
    padrao = re.compile(re.escape(de), re.IGNORECASE)
    return lambda v: None if v is None else (padrao.sub(lambda _: para, str(v)) or None)


def _t_preencher(colunas: list[dict[str, Any]], opcoes: dict[str, Any]) -> Callable[[Any], Any]:
    valor = str(opcoes.get("valor") or "").strip()
    if not valor:
        raise ErroBase("Escreva o valor para as células vazias.")
    return lambda v: valor if v in (None, "") else v


APAGAM = {"duplicados", "vazias"}  # tratamentos que tiram linhas
_POR_CELULA = {
    "espacos": ("Arrumou os espaços", _t_espacos),
    "maiusculas": ("Arrumou maiúsculas e minúsculas", _t_maiusculas),
    "substituir": ("Trocou um texto por outro", _t_substituir),
    "preencher": ("Preencheu as células vazias", _t_preencher),
}


def tratar(
    empresa_id: str | None,
    nome: str,
    acao: str,
    colunas: list[str],
    opcoes: dict[str, Any] | None = None,
    *,
    aplicar: bool = False,
    autor: str = "",
) -> dict[str, Any]:
    """Mudança em massa. Com ``aplicar=False`` só conta e mostra exemplos (antes → depois)."""
    opcoes = opcoes or {}
    with _abrir(empresa_id, escrever=aplicar) as conexao:
        tabela = _meta(conexao, nome)
        alvos = [_achar(tabela, c) for c in colunas]
        if not alvos and acao != "vazias":
            raise ErroBase("Escolha a coluna.")
        linhas = [dict(li) for li in conexao.execute(f"SELECT * FROM {_q(nome)} ORDER BY id")]
        nova: dict[str, Any] | None = None
        trocas: dict[int, dict[str, Any]] = {}
        apagar_ids: list[int] = []
        exemplos: list[dict[str, Any]] = []
        rotulos = ", ".join(c["rotulo"] for c in alvos)

        if acao in _POR_CELULA:
            titulo, fabrica = _POR_CELULA[acao]
            funcao = fabrica(alvos, opcoes)
            for linha in linhas:
                for coluna in alvos:
                    antes = linha[coluna["nome"]]
                    depois = guardar(coluna, funcao(antes))
                    if depois != antes:
                        trocas.setdefault(linha["id"], {})[coluna["nome"]] = depois
                        exemplos.append({"antes": antes, "depois": depois})
            descricao = f"{titulo} em {rotulos}"
        elif acao in ("duplicados", "vazias"):
            descricao = (
                f"Tirou repetidos por {rotulos}" if alvos else "Apagou as linhas vazias"
            )
            vistos: dict[tuple, dict[str, Any]] = {}
            campos = [c["nome"] for c in tabela["colunas"]]
            for linha in linhas:
                if acao == "vazias":
                    if all(linha[c] in (None, "") for c in campos):
                        apagar_ids.append(linha["id"])
                    continue
                chave = tuple(_chave(linha[c["nome"]]) for c in alvos)
                if not any(chave):
                    continue
                if chave in vistos:
                    # fica a mais antiga, completada com o que só a repetida tinha
                    fica = vistos[chave]
                    for campo in campos:
                        if fica[campo] in (None, "") and linha[campo] not in (None, ""):
                            fica[campo] = linha[campo]
                            trocas.setdefault(fica["id"], {})[campo] = linha[campo]
                    apagar_ids.append(linha["id"])
                    principal = linha[campos[0]]
                    exemplos.append({"antes": principal, "depois": None})
                else:
                    vistos[chave] = linha
        elif acao in ("separar", "juntar"):
            separador = str(opcoes.get("separador") or " ")
            rotulo = _rotular(str(opcoes.get("rotulo") or ""))
            if not rotulo:
                raise ErroBase("Dê um nome para a nova coluna.")
            if any(_chave(c["rotulo"]) == _chave(rotulo) for c in tabela["colunas"]):
                raise ErroBase(f"Já existe uma coluna chamada {rotulo}.")
            nova = _nova_coluna(rotulo, "texto", None, {c["nome"] for c in tabela["colunas"]})
            if acao == "juntar" and len(alvos) < 2:
                raise ErroBase("Escolha duas ou mais colunas para juntar.")
            for linha in linhas:
                if acao == "juntar":
                    partes = [str(linha[c["nome"]]) for c in alvos if linha[c["nome"]] is not None]
                    junto = separador.join(partes) or None
                    if junto:
                        trocas[linha["id"]] = {nova["nome"]: junto}
                        exemplos.append({"antes": " + ".join(partes), "depois": junto})
                    continue
                antes = linha[alvos[0]["nome"]]
                inicio, achou, resto = str(antes or "").partition(separador)
                if achou and resto.strip():
                    trocas[linha["id"]] = {
                        alvos[0]["nome"]: guardar(alvos[0], inicio),
                        nova["nome"]: resto.strip(),
                    }
                    depois = f"{inicio.strip()} | {resto.strip()}"
                    exemplos.append({"antes": antes, "depois": depois})
            verbo = "Separou" if acao == "separar" else "Juntou"
            descricao = f"{verbo} {rotulos} em {rotulo}"
        else:
            raise ErroBase(f"Tratamento desconhecido: {acao}.")

        mudam = len(apagar_ids) if acao in ("duplicados", "vazias") else len(trocas)
        if aplicar and mudam:
            _fotografar(conexao, tabela, descricao, autor)
            if nova:
                _adicionar_coluna(conexao, tabela, nova)
            for id_linha, valores in trocas.items():
                partes = ", ".join(f"{_q(c)} = ?" for c in valores)
                conexao.execute(
                    f"UPDATE {_q(nome)} SET {partes} WHERE id = ?", [*valores.values(), id_linha]
                )
            conexao.executemany(
                f"DELETE FROM {_q(nome)} WHERE id = ?", [(i,) for i in apagar_ids]
            )
    return {
        "mudam": mudam,
        "exemplos": exemplos[:5],
        "descricao": descricao,
        "aplicado": bool(aplicar and mudam),
    }


# --------------------------------------------------------------------------- planilhas


def ler_arquivo(arquivo: dict[str, str]) -> tuple[list[str], Linhas]:
    """Lê ``{"nome", "base64"}`` de um .xlsx, .csv ou .txt (colado) → (cabeçalho, linhas)."""
    nome = str(arquivo.get("nome") or "").lower()
    try:
        dados = base64.b64decode(arquivo.get("base64") or "", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ErroBase("Não consegui receber o arquivo. Tente de novo.") from exc
    if not dados:
        raise ErroBase("O arquivo está vazio.")
    if len(dados) > LIMITE_ARQUIVO:
        raise ErroBase("O arquivo passa de 10 MB. Divida-o em partes menores.")
    if nome.endswith((".xlsx", ".xlsm")):
        brutas = _ler_excel(dados)
    elif nome.endswith((".csv", ".txt", ".tsv")):
        brutas = _ler_csv(dados)
    else:
        raise ErroBase("Use uma planilha .xlsx ou .csv. No Excel antigo, salve como .xlsx.")
    brutas = [li for li in brutas if any(v not in (None, "") for v in li)]
    if not brutas:
        raise ErroBase("Não encontrei nenhum dado na planilha.")
    # título acima da tabela: o cabeçalho é a primeira linha tão cheia quanto as demais
    cheias = [sum(v not in (None, "") for v in li) for li in brutas[:20]]
    inicio = next(i for i, n in enumerate(cheias) if n >= max(cheias) * 0.6)
    cabecalho: list[str] = []
    for posicao, valor in enumerate(brutas[inicio], start=1):
        rotulo = _rotular(str(valor)) if valor not in (None, "") else ""
        if not rotulo and not any(
            posicao <= len(li) and li[posicao - 1] not in (None, "") for li in brutas[inicio + 1 :]
        ):
            cabecalho.append("")
            continue
        base, numero = rotulo or f"Coluna {posicao}", 2
        rotulo = base
        while _chave(rotulo) in {_chave(c) for c in cabecalho}:
            rotulo, numero = f"{base} {numero}", numero + 1
        cabecalho.append(rotulo)
    uteis = [(i, c) for i, c in enumerate(cabecalho) if c]
    if len(uteis) > LIMITE_COLUNAS:
        raise ErroBase(f"A planilha tem mais de {LIMITE_COLUNAS} colunas.")
    linhas = [
        {c: (li[i] if i < len(li) else None) for i, c in uteis} for li in brutas[inicio + 1 :]
    ]
    return [c for _, c in uteis], linhas


def _ler_excel(dados: bytes) -> list[list[Any]]:
    import openpyxl

    try:
        livro = openpyxl.load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - arquivo corrompido ou protegido por senha
        raise ErroBase("Não consegui abrir a planilha. Ela está com senha ou danificada?") from exc
    try:
        linhas = []
        for linha in livro.worksheets[0].iter_rows(values_only=True):
            linhas.append(list(linha[: LIMITE_COLUNAS * 2]))
            if len(linhas) > LIMITE_LINHAS + 20:
                raise ErroBase("A planilha tem linhas demais. O limite é de 50.000.")
        return linhas
    finally:
        livro.close()


def _ler_csv(dados: bytes) -> list[list[Any]]:
    for codificacao in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            conteudo = dados.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    primeira = conteudo.lstrip().split("\n", 1)[0]
    separador = max("\t;,|", key=primeira.count)
    linhas = list(csv.reader(io.StringIO(conteudo, newline=""), delimiter=separador))
    if len(linhas) > LIMITE_LINHAS + 20:
        raise ErroBase("A planilha tem linhas demais. O limite é de 50.000.")
    return linhas


def inferir_colunas(cabecalho: list[str], linhas: Linhas) -> list[dict[str, Any]]:
    """Tipo de cada coluna pelo nome e confirmado pelo conteúdo."""
    usados: set[str] = set()
    colunas = []
    for rotulo in cabecalho:
        valores = [li[rotulo] for li in linhas[:500] if li.get(rotulo) not in (None, "")]
        coluna = _coluna(rotulo, usados)

        def combina(tipo: str, amostra: list[Any] = valores) -> bool:
            certos = sum(problema({"tipo": tipo}, v) is None for v in amostra)
            return bool(amostra) and certos >= len(amostra) * 0.7

        tipo = coluna["tipo"]
        if tipo == "lista":
            distintos = {_chave(v): str(v).strip() for v in valores}
            if valores and len(distintos) <= 12:
                coluna["opcoes"] = list(distintos.values())
            elif valores:
                coluna["tipo"] = "texto"
        elif valores and not combina(tipo):
            coluna["tipo"] = "texto"
        if tipo == "texto" and valores:
            codigos = any(re.match(r"0\d", str(v)) for v in valores)
            for candidato in ("email", "data", "documento", "telefone"):
                if combina(candidato):
                    coluna["tipo"] = candidato
                    break
            else:
                if not codigos and combina("numero") and "codigo" not in coluna["nome"]:
                    coluna["tipo"] = "numero"
        if coluna["tipo"] != "lista":
            coluna.pop("opcoes", None)
        coluna["origem"] = rotulo
        colunas.append(coluna)
    return colunas


def espiar(empresa_id: str | None, arquivo: dict[str, str]) -> dict[str, Any]:
    _exigir_excel(empresa_id)
    cabecalho, linhas = ler_arquivo(arquivo)
    colunas = inferir_colunas(cabecalho, linhas)
    return {
        "colunas": colunas,
        "total": len(linhas),
        "amostra": [
            {c["nome"]: guardar(c, li.get(c["origem"])) for c in colunas} for li in linhas[:5]
        ],
    }


def _origem(arquivo: dict[str, str]) -> str:
    nome = str(arquivo.get("nome") or "")
    return "Importou dados colados" if nome == "colado.tsv" else f"Importou {nome or 'planilha'}"


def importar(
    empresa_id: str | None,
    nome: str,
    arquivo: dict[str, str],
    *,
    chave: str | None = None,
    autor: str = "",
) -> dict[str, Any]:
    """Traz uma planilha para uma tabela que já existe, casando as colunas pelo nome.

    Com ``chave`` (ex.: CNPJ), quem já está na tabela é atualizado em vez de repetido; célula
    vazia na planilha não apaga o que já existe.
    """
    _exigir_excel(empresa_id)
    cabecalho, linhas = ler_arquivo(arquivo)
    with _abrir(empresa_id, escrever=True) as conexao:
        tabela = _meta(conexao, nome)
        por_chave = {_chave(c["rotulo"]): c for c in tabela["colunas"]}
        por_chave.update({c["nome"]: c for c in tabela["colunas"]})
        inferidas = {c["origem"]: c for c in inferir_colunas(cabecalho, linhas)}
        _fotografar(conexao, tabela, _origem(arquivo), autor)
        mapa: dict[str, dict[str, Any]] = {}
        novas = []
        for rotulo in cabecalho:
            coluna = por_chave.get(_chave(rotulo)) or por_chave.get(nome_tecnico(rotulo))
            if not coluna:
                if len(tabela["colunas"]) >= LIMITE_COLUNAS:
                    raise ErroBase(f"Uma tabela pode ter até {LIMITE_COLUNAS} colunas.")
                modelo = inferidas[rotulo]
                coluna = _nova_coluna(
                    rotulo, modelo["tipo"], modelo.get("opcoes"),
                    {c["nome"] for c in tabela["colunas"]},
                )  # fmt: skip
                _adicionar_coluna(conexao, tabela, coluna)
                novas.append(rotulo)
            mapa[rotulo] = coluna
        prontas = [{c["nome"]: li.get(r) for r, c in mapa.items()} for li in linhas]
        atualizadas = 0
        if chave:
            alvo = _achar(tabela, chave)
            if chave not in {c["nome"] for c in mapa.values()}:
                raise ErroBase(f"A planilha não tem a coluna {alvo['rotulo']}.")
            existentes = {
                _chave(li["v"]): li["id"]
                for li in conexao.execute(f"SELECT id, {_q(chave)} AS v FROM {_q(nome)}")
                if li["v"] is not None
            }
            inserir = []
            for linha in prontas:
                id_linha = existentes.get(_chave(guardar(alvo, linha.get(chave))))
                if not id_linha:
                    inserir.append(linha)
                    continue
                valores = {
                    c["nome"]: v for c in mapa.values()
                    if (v := guardar(c, linha.get(c["nome"]))) is not None
                }  # fmt: skip
                partes = ", ".join(f"{_q(c)} = ?" for c in valores)
                conexao.execute(
                    f"UPDATE {_q(nome)} SET {partes} WHERE id = ?", [*valores.values(), id_linha]
                )
                atualizadas += 1
            prontas = inserir
        inseridas = _inserir(
            conexao, limites(empresa_id)["linhas"], nome, list(mapa.values()), prontas
        )
    return {"inseridas": inseridas, "atualizadas": atualizadas, "colunas_novas": novas}


def para_excel(empresa_id: str | None, nome: str | None = None) -> tuple[str, bytes]:
    """Planilha com uma tabela, ou com todas (uma aba para cada)."""
    _exigir_excel(empresa_id)
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    livro = openpyxl.Workbook()
    livro.remove(livro.active)
    with _abrir(empresa_id) as conexao:
        nomes = (
            [nome]
            if nome
            else [li["nome"] for li in conexao.execute("SELECT nome FROM _capivara_tabelas")]
        )
        if not nomes:
            raise ErroBase("Você ainda não tem tabelas para baixar.")
        for item in nomes:
            tabela = _meta(conexao, item)
            titulo = re.sub(r"[\[\]:*?/\\]", " ", tabela["rotulo"])[:31]
            aba = livro.create_sheet(titulo)
            aba.append([c["rotulo"] for c in tabela["colunas"]])
            for celula in aba[1]:
                celula.font = Font(bold=True, color="FFFFFF")
                celula.fill = PatternFill("solid", fgColor="1FA463")
            registros = conexao.execute(f"SELECT * FROM {_q(item)} ORDER BY id")
            for numero, linha in enumerate(registros, start=2):
                for i, c in enumerate(tabela["colunas"], start=1):
                    valor = linha[c["nome"]]
                    if valor is None:
                        continue
                    celula = aba.cell(row=numero, column=i)
                    if c["tipo"] == "data" and not problema(c, valor):
                        celula.value = date.fromisoformat(_data(valor))
                        celula.number_format = "DD/MM/YYYY"
                        continue
                    celula.value = valor
                    if isinstance(valor, str):
                        celula.data_type = "s"  # "=..." digitado é texto, não fórmula
                    elif c["tipo"] == "dinheiro":
                        celula.number_format = '"R$" #,##0.00'
            for i in range(1, len(tabela["colunas"]) + 1):
                aba.column_dimensions[get_column_letter(i)].width = 22
            aba.freeze_panes = "A2"
    saida = io.BytesIO()
    livro.save(saida)
    return (f"{nome or 'minhas-bases'}.xlsx", saida.getvalue())


# --------------------------------------------------------------------------- fluxos


def criar_fluxo(
    empresa_id: str | None,
    nome: str,
    quando: str,
    *,
    coluna: str | None = None,
    dias: int = 3,
    autor: str | None = None,
) -> dict[str, Any]:
    """Cria um fluxo pausado que já começa lendo a tabela. O segundo bloco só registra."""
    from .modelos_prontos import _grafo

    with _abrir(empresa_id) as conexao:
        tabela = _meta(conexao, nome)
    singular = no_singular(tabela["rotulo"])
    principal = tabela["colunas"][0]
    config: dict[str, Any] = {
        "credencial": garantir_credencial(empresa_id), "tabela": nome, "intervalo_minutos": 1,
        "limite": 50,
    }  # fmt: skip
    if quando == "novo":
        config.update(modo="novo_registro", coluna_controle="id")
        titulo = f"{tabela['rotulo']}: novo registro"
        aviso = f"Novo registro em {tabela['rotulo']}"
    elif quando == "mudou":
        config.update(modo="registro_alterado", coluna_data="atualizado_em", chave="id")
        titulo = f"{tabela['rotulo']}: registro alterado"
        aviso = f"Mudou um registro em {tabela['rotulo']}"
    elif quando == "prazo":
        alvo = _achar(tabela, coluna or "")
        if alvo["tipo"] != "data":
            raise ErroBase("Escolha uma coluna do tipo data.")
        dias = max(0, min(int(dias), 365))
        config.update(
            modo="prazo", coluna_data=alvo["nome"], chave="id", prazo_quando="antes",
            prazo_quantidade=dias, prazo_unidade="dias",
        )  # fmt: skip
        titulo = f"{tabela['rotulo']}: {dias} dias antes de {alvo['rotulo']}"
        aviso = f"Faltam {dias} dias para {alvo['rotulo']}"
    else:
        raise ErroBase("Escolha quando o fluxo deve rodar.")
    passos = [
        {"tipo": "gatilho_banco", "nome": tabela["rotulo"], "icone": "⛁", "config": config},
        {
            "tipo": "log",
            "nome": "Troque por e-mail, WhatsApp...",
            "icone": "✎",
            "config": {"mensagem": f"{aviso}: {{{{ entrada.{principal['nome']} }}}}"},
        },
    ]
    grafo = _grafo(passos)
    saas.verificar_limite_fluxos(empresa_id)
    saas.verificar_grafo(empresa_id, grafo)
    return db.criar_workflow(
        titulo[:120], f"Lê a tabela de {singular} em Minhas bases.", grafo, ativo=False,
        empresa_id=empresa_id, autor=autor,
    )  # fmt: skip
