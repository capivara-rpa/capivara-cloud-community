# Capivara Cloud

Automação de APIs em português, com workflows visuais, conectores prontos,
credenciais cifradas e execução observável.

> Produto separado do **Capivara / RPA Brasil**. A Lagoa continua sendo
> o orquestrador de robôs; o Cloud é a plataforma API-first estilo Zapier,
> Power Automate e n8n.

> **Espaço da comunidade:** este é um **snapshot funcional** do Cloud oficial,
> mantido para testar ideias, RFCs, exemplos e conectores propostos pela
> comunidade. O código estável fica em
> [`capivara-rpa/capivara-cloud`](https://github.com/capivara-rpa/capivara-cloud).

## Como usar este snapshot

- O código do produto está presente aqui para rodar, testar e propor mudanças.
- Use [`CONTRIBUTING.md`](CONTRIBUTING.md), [`GOVERNANCA.md`](GOVERNANCA.md),
  [`ideias/`](ideias/) e [`conectores/`](conectores/) para avaliar propostas.
- Para produção, prefira o repositório oficial do Cloud.
- A sincronização com o produto preserva `ideias/`, `conectores/` e os documentos
  de governança deste repositório.

## O que já funciona

- Editor visual com **Drawflow**: arraste blocos, conecte e configure.
- Workflows com **gatilho manual** e **webhook** (`POST /api/webhooks/{id}`).
- **Gatilhos de dados** (estilo Zapier): vigiam uma tabela do banco (PostgreSQL, MySQL,
  SQL Server, SQLite) ou uma planilha (Google Sheets, Excel) e disparam o fluxo a cada
  registro novo, alterado ou inativo há X dias.
- **Modelos** para varejo e e-commerce: boas-vindas ao novo cliente, confirmação
  de compra, cliente há meses sem comprar e atualização de pedido, por e-mail ou pelo
  **WhatsApp oficial** (Cloud API da Meta, com templates aprovados).
- Execução com **trace por passo** (entrada, saída, duração e erro).
- Credenciais **cifradas com Fernet**; a API só devolve valores mascarados.
- Catálogo com **71 conectores**: gatilhos de banco e planilha, banco de dados (PostgreSQL, MySQL, SQL Server, SQLite), e-mail SMTP/IMAP (envio, leitura e anexos),
  Microsoft 365 via Graph (Outlook, Teams, Calendar, Excel Online, OneDrive,
  usuários, grupos, SharePoint, Planner e To Do), Google Workspace (Drive,
  Docs, Gmail, Agenda, Tasks, Contacts, Forms e BigQuery), Git (GitLab,
  Bitbucket, GitHub Issues/Actions/Releases e Jira), Zoom, Calendly, Pipedrive,
  HubSpot, Excel local, Slack, Teams, Google Sheets, HTTP, Telegram, Discord,
  Notion, Airtable, GitHub, Stripe, OpenAI, WhatsApp, variáveis (renderizar,
  validar, mesclar, mapear e tabela de decisão), utilidades Brasil,
  transformações, condição, JSON, espera, log e fim, além de **SAP Document AI**
  (OAuth, capacidades, clientes, upload e extração de documentos), **SAP S/4HANA —
  Business Partner** (fornecedores e clientes com endereço, CNPJ/CPF e banco) e **Oracle
  Fusion — Fornecedores** (fornecedor, endereço, site, contato e conta bancária) e
  **TOTVS — Fornecedores** (Protheus/RM: fornecedor, endereço, conta e contatos).
- **PushinPay (PIX)**: cobrança com QR Code, consulta, estorno, saque, saldo,
  assinaturas, boletos e leitura do webhook.
- **Funções Capivara**: 5 nós com 167 ações prontas — Datas (dias úteis, feriados,
  competência), Números (R$, %, rateio, extenso), Variáveis e listas, Texto
  (extrair CPF/CNPJ/valores) e Documentos BR (PIS, placa, NF-e, boleto, Pix).
- Paleta com filtros por conjunto e **logos reais** das tecnologias.
- **Swagger** em `/docs`, ReDoc em `/redoc` e OpenAPI em `/openapi.json`.
- Bloqueio de SSRF para URLs locais/privadas (liberável em desenvolvimento).
- Tema claro/escuro e identidade visual Capivara.
- **Minhas bases**: o cliente sem banco de dados cria e edita as próprias tabelas na tela
  (fornecedores, clientes...), com validação de CNPJ/telefone/data, histórico para desfazer e
  cópia diária. Cada tabela já serve de fonte para os fluxos. Apagar exige a permissão
  `bases.apagar`: no primeiro início é criado o usuário **Administrador DBA**
  (`dba@capivara.local`), com senha sorteada em `data/dba_inicial.txt`.
  Na community: até 3 tabelas de 1.000 registros cada, sem importar nem baixar planilhas.
- Login com **RBAC** (usuários, papéis, permissões e sessão), igual ao modelo
  da Lagoa; senha com PBKDF2, cookie `HttpOnly` e auditoria de acessos.

## Rodar localmente

Requisitos: Python 3.11+.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python -m app.main
```

Abra <http://127.0.0.1:8787/>. No primeiro acesso, entre com
`admin@capivara.local` / `admin` (ou com `CAPIVARA_CLOUD_ADMIN_EMAIL` e
`CAPIVARA_CLOUD_ADMIN_SENHA` do seu `.env`) e troque a senha na aba
**Acessos**. O Swagger fica em <http://127.0.0.1:8787/docs>.

Também dá para usar o wrapper:

```bash
./scripts/run.sh
```

No Windows:

```bat
scripts\run.bat
```

## Estrutura

```text
app/
  main.py        FastAPI, rotas e Swagger
  acesso.py      RBAC, sessão e verificações de permissão
  engine.py      motor de execução do grafo
  agendador.py   execuções recorrentes (intervalo/diário/cron)
  connectors.py  catálogo + handlers dos conectores
  db.py          SQLite (workflows, execuções, credenciais, agendamentos e acessos)
  security.py    Fernet, máscara de segredos, PBKDF2 e tokens
  template.py    resolução de {{ variáveis }}, JSON e validação de URL
  exemplos.py    workflows de exemplo
  schemas.py     modelos Pydantic
  static/        UI (HTML/CSS/JS + Drawflow vendorizado)
data/            banco, chave e saídas (gitignored)
docs/            escopo, arquitetura e conectores
tests/           pytest
```

## Endpoints principais

| Método | Caminho | Descrição |
| --- | --- | --- |
| GET | `/api/health` | Saúde da API |
| GET | `/api/config` | Versão e metadados |
| POST | `/api/auth/login` | Login (cookie HttpOnly + token) |
| POST | `/api/auth/logout` | Encerra a sessão |
| GET | `/api/auth/me` | Usuário autenticado e permissões |
| GET | `/api/conectores` | Catálogo de conectores |
| GET | `/api/workflows` | Lista fluxos |
| POST | `/api/workflows` | Cria fluxo |
| GET | `/api/workflows/{id}` | Detalha fluxo |
| PUT | `/api/workflows/{id}` | Atualiza grafo |
| DELETE | `/api/workflows/{id}` | Remove fluxo |
| POST | `/api/workflows/{id}/executar` | Executa manualmente |
| POST | `/api/webhooks/{id}` | Dispara por webhook |
| GET | `/api/agendamentos` | Lista agendamentos |
| POST | `/api/agendamentos` | Cria agendamento recorrente |
| POST | `/api/agendamentos/verificar` | Verifica agendamentos vencidos agora |
| GET | `/api/agendamentos/{id}` | Detalha agendamento |
| PUT | `/api/agendamentos/{id}` | Atualiza, pausa ou ativa |
| DELETE | `/api/agendamentos/{id}` | Remove agendamento |
| POST | `/api/agendamentos/{id}/executar` | Executa agora |
| GET | `/api/gatilhos` | Fluxos com gatilho de dados e o estado de cada um |
| POST | `/api/gatilhos/verificar` | Verifica agora os gatilhos devidos |
| POST | `/api/gatilhos/{id}/verificar` | Verifica o gatilho de um fluxo (mesmo pausado) |
| POST | `/api/gatilhos/{id}/reiniciar` | Recomeça o gatilho (novo ponto de partida) |
| POST | `/api/bancos/tabelas` | Lista as tabelas de uma credencial de banco |
| POST | `/api/bancos/colunas` | Lista as colunas de uma tabela |
| GET | `/api/modelos` | Lista os modelos |
| POST | `/api/modelos/{id}/usar` | Cria um fluxo (pausado) a partir do modelo |
| POST | `/api/modelos/banco-exemplo` | Cria a lojinha SQLite de exemplo e a credencial |
| GET | `/api/execucoes` | Histórico |
| GET | `/api/execucoes/{id}` | Trace completo |
| GET | `/api/credenciais` | Lista mascarada |
| POST | `/api/credenciais` | Cria credencial cifrada |
| DELETE | `/api/credenciais/{id}` | Remove credencial |
| GET | `/api/usuarios` | Lista usuários |
| POST | `/api/usuarios` | Cria usuário |
| POST | `/api/usuarios/{id}/acao` | Ativa, desativa, troca admin ou senha |
| GET | `/api/papeis` | Lista papéis |
| POST | `/api/papeis` | Cria papel |
| POST | `/api/papeis/{id}/permissoes` | Define permissões do papel |
| GET | `/api/permissoes` | Permissões disponíveis |
| GET | `/api/auditoria` | Auditoria de acessos |

Exemplo de webhook:

```bash
curl -X POST http://127.0.0.1:8787/api/webhooks/SEU_ID \
  -H "Content-Type: application/json" \
  -d '{"nome":"Arthur","email":"arthur@exemplo.com"}'
```

## Agendamentos

O menu **Agendamentos** cria execuções recorrentes sem dependência externa.
São três tipos: `intervalo` (`15m`, `1h`, `30s`, `1d`), `diario`
(`09:30`) e `cron` (5 campos, aceitando `*/15`, `9-18`, listas e
`seg-sex`). Cada agendamento pode ser pausado, reativado, executado agora
e mostra a próxima execução e o último erro. A verificação roda em uma
thread do próprio servidor a cada `CAPIVARA_CLOUD_INTERVALO_AGENDADOR`
segundos; o botão **Verificar agora** força uma checagem imediata.

## Modelos e gatilhos de dados

Na **Visão geral**, a caixa **"O que você quer automatizar?"** entende a descrição em português
(sem IA, por palavras-chave e regras em `app/intencao.py`): reconhece canal, prazo ("há 5 dias",
"na véspera"), status e público, sugere os 3 modelos mais próximos e abre o escolhido já
preenchido. As frases ficam em `GET /api/intencoes`; filtre `confianca=baixa` para descobrir
modelos que faltam.

O menu **Modelos** lista 135 modelos em 10 áreas (Vendas e e-commerce, Financeiro,
Atendimento, Saúde e serviços, Educação, Imobiliário, Logística, RH e pessoas, Eventos,
Operação e dados), com busca e filtro por canal (e-mail, WhatsApp, equipe no Teams/Slack,
dados). 110 deles vêm de fichas declarativas (`app/modelos_fichas.py`, compiladas por
`app/modelos_catalogo.py`): para criar um modelo novo, basta escrever uma ficha. Exemplos: boas-vindas, confirmação de compra, pedido
não pago, cobrança PIX (PushinPay), conta a vencer, inadimplência, avaliação pós-entrega,
chamado aberto, lembrete de horário, admissão (e-mail + Teams), planilha → banco e
banco → planilha, entre outros. Escolha um,
indique a conexão do banco, as tabelas e colunas (a tela sugere os nomes reais) e a conta
de envio: o fluxo é criado **pausado**. Rode uma vez para testar com o registro mais
recente e ative pelo botão **○ Pausado** no editor ou no quadro **Gatilhos de dados** em
Agendamentos. Sem banco por perto, **Criar banco de exemplo** gera uma lojinha SQLite.

Para WhatsApp, o modelo mostra o texto do template a cadastrar no WhatsApp Manager
(boas-vindas e "sentimos sua falta" são **marketing** e exigem opt-in; confirmação e
atualização de pedido são **utilidade**). Drivers de banco:
`pip install -e ".[bancos]"`. Detalhes em [docs/CONECTORES.md](docs/CONECTORES.md).

## Variáveis de ambiente

| Variável | Default | Para que serve |
| --- | --- | --- |
| `CAPIVARA_CLOUD_DATA` | `./data` | Pasta de dados |
| `CAPIVARA_CLOUD_BANCO` | `data/cloud.db` | Banco SQLite |
| `CAPIVARA_CLOUD_CHAVE` | `data/cloud.key` | Arquivo da chave Fernet |
| `CAPIVARA_CLOUD_KEY` | vazio | Chave Fernet inline |
| `CAPIVARA_CLOUD_HOST` | `127.0.0.1` | Host do servidor |
| `CAPIVARA_CLOUD_PORTA` | `8787` | Porta do servidor |
| `CAPIVARA_CLOUD_PERMITIR_REDE_LOCAL` | `false` | Libera HTTP para localhost/rede privada |
| `CAPIVARA_CLOUD_AGENDADOR` | `true` | Liga a thread de agendamentos |
| `CAPIVARA_CLOUD_INTERVALO_AGENDADOR` | `60` | Intervalo mínimo de verificação (segundos) |
| `CAPIVARA_CLOUD_FUSO` | `America/Sao_Paulo` | Fuso para `diario` e `cron` |
| `CAPIVARA_CLOUD_AUTH` | `true` | Exige login e RBAC |
| `CAPIVARA_CLOUD_ADMIN_EMAIL` | `admin@capivara.local` | E-mail do admin inicial |
| `CAPIVARA_CLOUD_ADMIN_SENHA` | `admin` | Senha do admin inicial |
| `CAPIVARA_CLOUD_SESSAO_HORAS` | `12` | Duração da sessão |

## Segurança

- Credenciais são cifradas antes de ir para o SQLite.
- A listagem devolve apenas valores mascarados.
- Segredos conhecidos (`senha`, `token`, `headers`, etc.) são mascarados no trace.
- URLs privadas/localhost são bloqueadas por padrão para reduzir SSRF.
- Login usa PBKDF2-HMAC-SHA256 para senhas e tokens com apenas o hash no banco.
- A sessão vai em cookie `HttpOnly` (ou `Authorization: Bearer` para integrações).
- Papéis limitam rotas e ações da UI; administradores têm acesso total.
- Para produção, coloque atrás de HTTPS e troque a senha/admin padrão; uma
  chave gerenciada (KMS/keyring) ainda é recomendada.

## Qualidade

```bash
ruff check app tests
pytest
python -m compileall app
```

## Status

MVP local em desenvolvimento. Editor visual, motor de execução, conectores,
agendamentos e RBAC já funcionam. Ainda estão fora de escopo a execução
distribuída, filas e cobrança.

## Comunidade

Sugestões, RFCs e exemplos: <https://github.com/capivara-rpa/capivara-cloud-community>.

## Licença

MIT.
