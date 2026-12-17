"""Minhas bases: da pergunta "o que você quer salvar?" até o fluxo lendo a tabela."""

from __future__ import annotations

import base64
import io
import uuid

import openpyxl
import pytest

from app import acesso, bancos, bases, db, edicao, gatilhos, saas
from app.config import PASTA_DADOS


@pytest.fixture(autouse=True)
def base_limpa(monkeypatch):
    # a suíte roda igual nas duas edições; as travas têm testes próprios
    monkeypatch.setattr(edicao, "COMMUNITY", False)

    def limpar():
        for arquivo in bases.PASTA.rglob("*.db") if bases.PASTA.exists() else []:
            arquivo.unlink()

    limpar()
    yield
    limpar()


def arquivo(nome: str, conteudo: str | bytes) -> dict[str, str]:
    dados = conteudo.encode() if isinstance(conteudo, str) else conteudo
    return {"nome": nome, "base64": base64.b64encode(dados).decode()}


def criar(rotulo="Fornecedores", campos="nome, cnpj, telefone, cidade", linhas=()):
    tabela = bases.criar(None, rotulo, bases.entender_campos(campos))
    for linha in linhas:
        bases.salvar_linha(None, tabela["nome"], linha)
    return tabela["nome"]


def valores(tabela, coluna):
    return [li["valores"][coluna] for li in bases.abrir(None, tabela)["linhas"]][::-1]


# ------------------------------------------------------------------ linguagem


@pytest.mark.parametrize(
    ("frase", "rotulo", "nome", "singular"),
    [
        ("fornecedores", "Fornecedores", "fornecedores", "fornecedor"),
        ("quero salvar meus clientes", "Clientes", "clientes", "cliente"),
        ("Contas a receber", "Contas a receber", "contas_a_receber", "conta a receber"),
        ("funcionarios", "Funcionários", "funcionarios", "funcionário"),
        ("lista de veiculos", "Veículos", "veiculos", "veículo"),
        ("orçamentos.", "Orçamentos", "orcamentos", "orçamento"),
        ("dados", "Dados", "dados", "dado"),
    ],
)
def test_entende_o_assunto(frase, rotulo, nome, singular):
    entendido = bases.entender_assunto(frase)
    assert (entendido["rotulo"], entendido["nome"], entendido["singular"]) == (
        rotulo, nome, singular,
    )  # fmt: skip
    assert entendido["sugestoes"]


def test_entende_os_campos_do_jeito_que_a_pessoa_escreve():
    colunas = bases.entender_campos("nome, endereço, telefone, cnpj e email, etc...")
    assert [(c["rotulo"], c["tipo"]) for c in colunas] == [
        ("Nome", "texto"), ("Endereço", "texto"), ("Telefone", "telefone"),
        ("CNPJ", "documento"), ("E-mail", "email"),
    ]  # fmt: skip
    assert [c["nome"] for c in bases.entender_campos("id, criado_em")] == [
        "codigo", "criado_em_informado",
    ]  # fmt: skip


def test_tipos_adivinhados_pelo_nome():
    tipos = {
        "Data de vencimento": "data", "Valor da parcela": "dinheiro", "Quantidade": "numero",
        "WhatsApp": "telefone", "CEP": "cep", "Situação": "lista", "Pago": "sim_nao",
        "Observações": "texto", "Aniversário": "data",
    }  # fmt: skip
    assert {nome: bases.adivinhar_tipo(nome) for nome in tipos} == tipos


# ------------------------------------------------------------------ valores


@pytest.mark.parametrize(
    ("tipo", "entrada", "guardado", "certo"),
    [
        ("documento", "11222333000181", "11.222.333/0001-81", True),
        ("documento", "12.ABC.345/01DE-35", "12.ABC.345/01DE-35", True),
        ("documento", 191, "000.000.001-91", True),
        ("documento", "11222333000182", "11222333000182", False),
        ("telefone", "11987654321", "(11) 98765-4321", True),
        ("telefone", "98765-4321", "98765-4321", False),
        ("dinheiro", "R$ 1.234,56", 1234.56, True),
        ("numero", "1.234", 1234, True),
        ("numero", "3.5", 3.5, True),
        ("numero", "três", "três", False),
        ("data", "5/1/27", "2027-01-05", True),
        ("data", "31/02/2027", "31/02/2027", False),
        ("cep", 1310100, "01310-100", True),
        ("sim_nao", "S", "sim", True),
        ("email", "Ana@Loja.com", "ana@loja.com", True),
        ("texto", "  oi ", "oi", True),
    ],
)
def test_valor_vai_formatado_ou_como_veio(tipo, entrada, guardado, certo):
    coluna = {"tipo": tipo}
    assert bases.guardar(coluna, entrada) == guardado
    assert (bases.problema(coluna, guardado) is None) is certo


# ------------------------------------------------------------------ editar


def test_criar_editar_buscar_e_conferir():
    nome = criar(
        linhas=[
            {"nome": "Padaria São João", "cnpj": "11222333000181", "telefone": "1133334444"},
            {"nome": "Mercado Bom", "cnpj": "123", "cidade": "Santos"},
        ]
    )
    aberta = bases.abrir(None, nome)
    assert (aberta["total"], aberta["conferir"]) == (2, 1)
    assert aberta["linhas"][0]["avisos"] == {"cnpj": "o dígito não confere"}
    assert bases.abrir(None, nome, busca="sao joao")["encontradas"] == 1
    assert bases.abrir(None, nome, busca="11222333")["encontradas"] == 1
    assert bases.abrir(None, nome, busca="100%")["encontradas"] == 0
    assert bases.abrir(None, nome, conferir=True)["encontradas"] == 1
    ordenada = bases.abrir(None, nome, ordem="nome")["linhas"]
    assert [li["valores"]["nome"] for li in ordenada] == ["Mercado Bom", "Padaria São João"]
    with pytest.raises(bases.ErroBase, match="já tem uma tabela"):
        criar("fornecedores")


def test_mudar_o_tipo_converte_e_nao_conta_como_alteracao():
    nome = criar("Produtos", "nome, tamanho", [{"nome": "A", "tamanho": "9"},
                                                {"nome": "B", "tamanho": "10"}])  # fmt: skip
    with bases._abrir(None) as conexao:
        antes = [li[0] for li in conexao.execute("SELECT atualizado_em FROM produtos")]
    bases.mudar_coluna(None, nome, "tamanho", tipo="numero", rotulo="Tamanho (cm)")
    with bases._abrir(None) as conexao:
        linhas = conexao.execute("SELECT tamanho, typeof(tamanho), atualizado_em FROM produtos")
        linhas = [tuple(li) for li in linhas]
    assert linhas == [(9, "integer", antes[0]), (10, "integer", antes[1])]
    # o nome técnico não muda: fluxo que lê "tamanho" continua funcionando
    assert bases.abrir(None, nome)["colunas"][1]["nome"] == "tamanho"
    etapa = bases.abrir(None, nome)["etapas"][0]["id"]
    bases.voltar(None, nome, etapa)
    assert valores(nome, "tamanho") == ["9", "10"]
    assert bases.abrir(None, nome)["colunas"][1]["rotulo"] == "Tamanho"


def test_apagar_tudo_tem_volta():
    nome = criar(linhas=[{"nome": "A"}, {"nome": "B"}])
    ids = [li["id"] for li in bases.abrir(None, nome)["linhas"]]
    bases.apagar_linhas(None, nome, ids)
    bases.apagar_coluna(None, nome, "cidade")
    assert bases.abrir(None, nome)["total"] == 0
    bases.voltar(None, nome, bases.abrir(None, nome)["etapas"][-1]["id"])
    assert valores(nome, "nome") == ["A", "B"]
    assert "cidade" in [c["nome"] for c in bases.abrir(None, nome)["colunas"]]
    # id novo não repete um que já existiu (o gatilho "novo registro" pularia a linha)
    assert bases.salvar_linha(None, nome, {"nome": "C"})["id"] > max(ids)


# ------------------------------------------------------------------ tratamentos


def test_previa_nao_muda_nada_e_aplicar_muda():
    nome = criar(linhas=[{"nome": "MARIA  DA SILVA"}, {"nome": "João"}])
    previa = bases.tratar(None, nome, "maiusculas", ["nome"], {"modo": "nome"})
    assert previa["mudam"] == 1 and not previa["aplicado"]
    assert valores(nome, "nome")[0] == "MARIA  DA SILVA"
    bases.tratar(None, nome, "maiusculas", ["nome"], {"modo": "nome"}, aplicar=True)
    assert valores(nome, "nome") == ["Maria da Silva", "João"]


def test_tirar_repetidos_completa_o_que_fica():
    nome = criar(
        linhas=[
            {"nome": "Loja A", "cnpj": "11222333000181"},
            {"nome": "Loja A Ltda", "cnpj": "11.222.333/0001-81", "cidade": "Campinas"},
            {"nome": "Sem CNPJ"},
            {"nome": "Também sem"},
        ]
    )
    assert bases.tratar(None, nome, "duplicados", ["cnpj"], aplicar=True)["mudam"] == 1
    assert valores(nome, "nome") == ["Loja A", "Sem CNPJ", "Também sem"]
    assert valores(nome, "cidade")[0] == "Campinas"


def test_separar_juntar_trocar_e_preencher():
    nome = criar("Contatos", "nome, cidade", [{"nome": "Ana Maria Souza"}, {"nome": "Beto"}])
    bases.tratar(None, nome, "separar", ["nome"], {"rotulo": "Sobrenome"}, aplicar=True)
    assert valores(nome, "nome") == ["Ana", "Beto"]
    assert valores(nome, "sobrenome") == ["Maria Souza", None]
    bases.tratar(None, nome, "preencher", ["cidade"], {"valor": "Santos"}, aplicar=True)
    opcoes = {"de": "santos", "para": r"S\1"}
    bases.tratar(None, nome, "substituir", ["cidade"], opcoes, aplicar=True)
    assert valores(nome, "cidade") == [r"S\1", r"S\1"]
    bases.tratar(None, nome, "juntar", ["nome", "sobrenome"], {"rotulo": "Completo"}, aplicar=True)
    assert valores(nome, "completo") == ["Ana Maria Souza", "Beto"]


# ------------------------------------------------------------------ planilhas


def test_planilha_vira_tabela_com_os_tipos_certos():
    livro = openpyxl.Workbook()
    for linha in (
        ["Relatório de clientes"], [],
        ["Razão Social", "CNPJ", "Contato", "Cód", "Última compra"],
        ["Loja A", 11222333000181, "(11) 98765-4321", "001", "05/01/2027"],
        ["Loja B", None, "(13) 3333-4444", "002", "06/01/2027"],
    ):  # fmt: skip
        livro.active.append(linha)
    memoria = io.BytesIO()
    livro.save(memoria)
    planilha = arquivo("clientes.xlsx", memoria.getvalue())
    visto = bases.espiar(None, planilha)
    assert visto["total"] == 2
    assert [c["tipo"] for c in visto["colunas"]] == [
        "texto", "documento", "telefone", "texto", "data",
    ]  # fmt: skip
    visto["colunas"][0]["rotulo"] = "Nome"  # a pessoa renomeou na tela: o dado vem junto
    tabela = bases.criar(None, "Clientes", visto["colunas"], arquivo=planilha)
    assert tabela["importadas"] == 2
    assert valores("clientes", "nome") == ["Loja A", "Loja B"]
    assert valores("clientes", "cnpj")[0] == "11.222.333/0001-81"


def test_importar_de_novo_atualiza_em_vez_de_repetir():
    nome = criar(linhas=[{"nome": "Loja A", "cnpj": "11222333000181", "cidade": "Santos"}])
    csv = "Nome;CNPJ;Cidade;E-mail\nLoja Nova;11222333000181;;a@a.com\nLoja C;;Itu;c@c.com\n"
    feito = bases.importar(None, nome, arquivo("x.csv", csv.encode("cp1252")), chave="cnpj")
    assert feito == {"inseridas": 1, "atualizadas": 1, "colunas_novas": ["E-mail"]}
    assert valores(nome, "nome") == ["Loja Nova", "Loja C"]
    assert valores(nome, "cidade") == ["Santos", "Itu"]  # célula vazia não apaga


def test_arquivo_ruim_tem_mensagem_clara():
    for nome, conteudo in (("a.pdf", "x"), ("a.xlsx", "não é planilha"), ("a.csv", "")):
        with pytest.raises(bases.ErroBase):
            bases.espiar(None, arquivo(nome, conteudo))


def test_excel_baixado_nao_executa_formula():
    nome = criar("Contatos", "nome, valor", [{"nome": "=1+1", "valor": "10,5"}])
    _, dados = bases.para_excel(None, nome)
    aba = openpyxl.load_workbook(io.BytesIO(dados)).active
    assert [c.value for c in aba[2]] == ["=1+1", 10.5]
    assert aba["A2"].data_type == "s"


# ------------------------------------------------------------------ ligação com os fluxos


def test_tabela_vira_fonte_de_dados_e_dispara_o_fluxo():
    nome = criar(linhas=[{"nome": "Já existia"}])
    credencial = db.obter_credencial(bases.CREDENCIAL, mascarar_dados=False)
    assert bancos.listar_tabelas(credencial["dados"]) == [nome]
    novo = bases.criar_fluxo(None, nome, "novo")
    mudou = bases.criar_fluxo(None, nome, "mudou")
    assert not novo["ativo"]
    assert {f["id"] for f in bases.fluxos_que_usam(None, nome)} == {novo["id"], mudou["id"]}
    for fluxo in (novo, mudou):
        assert gatilhos.verificar_gatilhos(fluxo["id"])["disparos"] == 0  # ponto de partida
    criada = bases.salvar_linha(None, nome, {"nome": "Chegou agora"})
    assert gatilhos.verificar_gatilhos(novo["id"])["disparos"] == 1
    assert gatilhos.verificar_gatilhos(mudou["id"])["disparos"] == 1
    bases.salvar_linha(None, nome, {"cidade": "Santos"}, criada["id"])
    assert gatilhos.verificar_gatilhos(novo["id"])["disparos"] == 0
    assert gatilhos.verificar_gatilhos(mudou["id"])["disparos"] == 1


def test_fluxo_de_prazo():
    from datetime import timedelta

    amanha = (gatilhos.agora_local() + timedelta(days=1)).strftime("%d/%m/%Y")
    nome = criar("Contas a receber", "cliente, vencimento", [
        {"cliente": "Ana", "vencimento": amanha}, {"cliente": "Beto", "vencimento": "01/01/2040"},
    ])  # fmt: skip
    fluxo = bases.criar_fluxo(None, nome, "prazo", coluna="vencimento", dias=3)
    assert gatilhos.verificar_gatilhos(fluxo["id"])["disparos"] == 1
    with pytest.raises(bases.ErroBase):
        bases.criar_fluxo(None, nome, "prazo", coluna="cliente")


def test_fluxo_grava_na_tabela_mas_nao_sai_dela():
    nome = criar(linhas=[{"nome": "A"}])
    cred = db.obter_credencial(bases.CREDENCIAL, mascarar_dados=False)["dados"]
    sql = "INSERT INTO fornecedores (nome) VALUES (?)"
    bancos.executar_banco({"acao": "executar", "sql": sql, "parametros": ["Do fluxo"]}, cred)
    assert valores(nome, "nome") == ["A", "Do fluxo"]
    for proibido in (
        "ATTACH DATABASE 'cloud.db' AS x", "DELETE FROM fornecedores", "DROP TABLE fornecedores",
        "ALTER TABLE fornecedores DROP COLUMN cidade", "CREATE TABLE extra (a)",
        "UPDATE _capivara_tabelas SET rotulo = 'x'", "DROP TRIGGER _capivara_fornecedores_teto",
    ):  # fmt: skip
        with pytest.raises(ValueError, match="não é permitido"):
            bancos.executar_banco({"acao": "executar", "sql": proibido}, cred)
    assert bases.abrir(None, nome)["total"] == 2


# ------------------------------------------------------------------ cópias e isolamento


def test_copia_diaria_e_copia_antes_de_apagar():
    nome = criar(linhas=[{"nome": "A"}])
    assert bases.situacao_copias(None)["total"] == 1
    bases.apagar(None, nome)
    copias = bases._copias(None)
    assert any(f"antes-de-apagar-{nome}" in c.name for c in copias)
    assert bases.listar(None)["tabelas"] == []
    criar()  # o nome fica livre de novo


def test_cada_empresa_tem_o_seu_arquivo():
    bases.criar("aaa-empresa", "Clientes", bases.entender_campos("nome"))
    bases.salvar_linha("aaa-empresa", "clientes", {"nome": "Só da A"})
    assert bases.listar("bbb-empresa")["tabelas"] == []
    bases.criar("bbb-empresa", "Clientes", bases.entender_campos("nome"))
    assert bases.abrir("bbb-empresa", "clientes")["total"] == 0
    assert bases.caminho("../../x").parent == bases.PASTA


# ------------------------------------------------------------------ rotas


def test_rotas_da_jornada_completa(cliente):
    assunto = cliente.post("/api/bases/entender", json={"frase": "fornecedores"}).json()
    colunas = cliente.post(
        "/api/bases/entender-campos", json={"frase": "nome, endereço, telefone, cnpj"}
    ).json()["colunas"]
    criada = cliente.post("/api/bases", json={"rotulo": assunto["rotulo"], "colunas": colunas})
    assert criada.status_code == 201, criada.text
    linha = cliente.post("/api/bases/fornecedores/linhas", json={"valores": {"nome": "A"}})
    assert linha.status_code == 201
    assert cliente.get("/api/bases").json()["tabelas"][0]["linhas"] == 1
    assert cliente.get("/api/bases/fornecedores/excel").content[:2] == b"PK"
    tabelas = cliente.post("/api/bancos/tabelas", json={"credencial": bases.CREDENCIAL})
    assert tabelas.json()["tabelas"] == ["fornecedores"]
    assert cliente.get("/api/bases/nao_existe").status_code == 400
    assert cliente.delete("/api/bases/fornecedores").json() == {"removido": True}


def test_sem_login_nao_entra(cliente_anonimo):
    assert cliente_anonimo.get("/api/bases").status_code == 401
    assert cliente_anonimo.post("/api/bases", json={}).status_code == 401


# ------------------------------------------------------------------ quem pode apagar


@pytest.fixture
def entrar(cliente_anonimo):
    """Cria um usuário com as permissões pedidas e devolve o cliente logado como ele."""

    def _entrar(*permissoes):
        marca = uuid.uuid4().hex[:8]
        papel = db.criar_papel(f"papel-{marca}", "", list(permissoes))
        db.criar_usuario("Fulano", f"{marca}@t.local", "senha-forte-1", papeis=[papel["id"]])
        corpo = {"email": f"{marca}@t.local", "senha": "senha-forte-1"}
        assert cliente_anonimo.post("/api/auth/login", json=corpo).status_code == 200
        return cliente_anonimo

    return _entrar


def test_quem_so_edita_nao_apaga_de_jeito_nenhum(entrar):
    nome = criar(linhas=[{"nome": "A", "cnpj": "11222333000181"},
                         {"nome": "A", "cnpj": "11222333000181"}])  # fmt: skip
    editor = entrar("bases.ver", "bases.gerir")
    raiz = f"/api/bases/{nome}"
    id_linha = bases.abrir(None, nome)["linhas"][0]["id"]
    assert editor.post(f"{raiz}/linhas/apagar", json={"ids": [id_linha]}).status_code == 403
    assert editor.delete(f"{raiz}/colunas/cidade").status_code == 403
    assert editor.delete(raiz).status_code == 403
    repetidos = {"acao": "duplicados", "colunas": ["cnpj"]}
    assert editor.post(f"{raiz}/tratar", json=repetidos).json()["mudam"] == 1  # só a prévia
    assert editor.post(f"{raiz}/tratar", json={**repetidos, "aplicar": True}).status_code == 403
    # editar, criar coluna e desfazer o próprio erro continuam liberados
    troca = {"acao": "substituir", "colunas": ["nome"], "opcoes": {"de": "A", "para": "B"}}
    assert editor.post(f"{raiz}/tratar", json={**troca, "aplicar": True}).status_code == 200
    etapa = bases.abrir(None, nome)["etapas"][0]["id"]
    assert editor.post(f"{raiz}/etapas/{etapa}/voltar").status_code == 200
    assert valores(nome, "nome") == ["A", "A"]
    # mas voltar para antes de uma linha nova a apagaria
    assert editor.post(f"{raiz}/linhas", json={"valores": {"nome": "Nova"}}).status_code == 201
    assert editor.post(f"{raiz}/etapas/{etapa}/voltar").status_code == 403
    assert bases.abrir(None, nome)["total"] == 3


def test_administrador_dba_ja_vem_pronto(cliente_anonimo):
    dba = next(u for u in db.listar_usuarios() if u["email"] == acesso.EMAIL_DBA)
    assert (dba["nome"], dba["admin"]) == ("Administrador DBA", False)
    assert set(dba["permissoes"]) == set(acesso.PERMISSOES_DBA)
    arquivo_senha = PASTA_DADOS / "dba_inicial.txt"
    assert arquivo_senha.stat().st_mode & 0o077 == 0
    senha = arquivo_senha.read_text().split("Senha: ")[1].split()[0]
    corpo = {"email": acesso.EMAIL_DBA, "senha": senha}
    assert cliente_anonimo.post("/api/auth/login", json=corpo).status_code == 200
    nome = criar(linhas=[{"nome": "A"}])
    assert cliente_anonimo.delete(f"/api/bases/{nome}").status_code == 200
    assert cliente_anonimo.get("/api/usuarios").status_code == 403
    # reiniciar não recria nem troca a senha
    db.iniciar_banco()
    assert arquivo_senha.read_text().split("Senha: ")[1].split()[0] == senha


# ------------------------------------------------------------------ travas do gratuito


def test_travas_da_community(cliente, monkeypatch):
    monkeypatch.setattr(edicao, "COMMUNITY", True)
    monkeypatch.setattr(bases, "GRATIS_LINHAS", 2)
    for rotulo in ("Um", "Dois", "Tres"):
        criar(rotulo, "nome")
    with pytest.raises(saas.LimitePlano, match="3 tabelas"):
        criar("Quatro", "nome")
    for valor in ("a", "b"):
        bases.salvar_linha(None, "um", {"nome": valor})
    cheia = cliente.post("/api/bases/um/linhas", json={"valores": {"nome": "c"}})
    assert cheia.status_code == 402
    cred = db.obter_credencial(bases.CREDENCIAL, mascarar_dados=False)["dados"]
    sql = {"acao": "executar", "sql": "INSERT INTO um (nome) VALUES ('por fora')"}
    with pytest.raises(Exception, match="Limite de 2 registros"):
        bancos.executar_banco(sql, cred)
    # sem planilha: nem baixar, nem importar, nem colar, nem criar a partir de uma
    planilha = arquivo("colado.tsv", "Nome\nX\n")
    assert cliente.get("/api/bases/excel").status_code == 402
    assert cliente.get("/api/bases/um/excel").status_code == 402
    assert cliente.post("/api/bases/espiar", json=planilha).status_code == 402
    assert cliente.post("/api/bases/um/importar", json={"arquivo": planilha}).status_code == 402
    cliente.delete("/api/bases/tres")
    nova = {"rotulo": "Nova", "colunas": [{"rotulo": "Nome"}], "arquivo": planilha}
    assert cliente.post("/api/bases", json=nova).status_code == 402
    # passou para a edição paga: o teto do banco acompanha
    monkeypatch.setattr(edicao, "COMMUNITY", False)
    assert bases.listar(None)["limites"]["tabelas"] is None
    bancos.executar_banco(sql, cred)
    assert bases.abrir(None, "um")["total"] == 3


def test_plano_gratis_do_saas_tem_as_mesmas_travas(monkeypatch):
    monkeypatch.setenv("CAPIVARA_CLOUD_SAAS", "true")
    empresa = db.criar_empresa(f"Loja {uuid.uuid4().hex[:6]}")["id"]
    assert bases.limites(empresa) == {"tabelas": 3, "linhas": 1000, "excel": False}
    saas.mudar_plano(empresa, "essencial")
    assert bases.limites(empresa)["excel"] is True
