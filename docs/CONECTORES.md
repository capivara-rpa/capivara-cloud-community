# Conectores do Capivara Cloud

O catálogo vivo está em `GET /api/conectores` e no Swagger. Cada conector tem
`tipo`, `categoria`, `conjunto`, `logo`, `campos`, `credencial_tipo` (quando
existe) e `docs`. A resposta também traz `conjuntos` para montar os filtros da
paleta.

Campos condicionais usam `mostrar_se`: um mapa `campo -> valores` que só exibe o
campo quando o valor atual do campo bate com a lista (por exemplo, `Para` só
aparece quando `acao` é `enviar`).

## Gatilhos

| Tipo | Nome | Como dispara |
| --- | --- | --- |
| `gatilho_manual` | Início manual | Botão **Rodar** no editor |
| `gatilho_webhook` | Webhook | `POST /api/webhooks/{id}` com JSON |
| `gatilho_banco` | Banco de dados | Vigia uma tabela (polling): novo registro, registro alterado, X dias sem atividade ou consulta própria |
| `gatilho_planilha` | Planilha | Vigia Google Sheets ou Excel: linha nova ou linha alterada |

### Gatilhos de dados (estilo Zapier)

O agendador verifica, no intervalo de cada gatilho (padrão 5 min), os fluxos **ativos**
cujo primeiro nó é `gatilho_banco` ou `gatilho_planilha`. Cada registro encontrado dispara
uma execução com o registro em `{{ entrada.coluna }}` (`NULL` chega como texto vazio).

| Modo | O que dispara | Progresso guardado |
| --- | --- | --- |
| `novo_registro` | Linhas com `coluna_controle` (id ou data de criação) maior que a última vista | maior valor visto |
| `registro_alterado` | Linhas com `coluna_data` mais nova; com `coluna_observada`, só quando ela muda (anterior em `{{ entrada._anterior }}`) | data + chave, e o valor por chave |
| `sem_atividade` | Clientes cujo último registro (ex.: pedido) completou `dias_sem_atividade`; junta a tabela de clientes | último registro por cliente (dispara 1 vez por ciclo) |
| `prazo` | A data de `coluna_data` está chegando (`antes`, ex.: vence em 3 dias) ou já passou (`depois`, ex.: vencida há 1 dia), com filtro opcional (`filtro_coluna = filtro_valor`); a data formatada chega em `{{ entrada.data_prazo }}` | data por chave (dispara 1 vez por data) |
| `consulta` | Linhas novas ou alteradas de um `SELECT` próprio, por `chave` | hash da linha por chave |
| `nova_linha` / `linha_alterada` | Planilha (Google Sheets ou Excel em `data/output`) | número da linha / hash por chave |

- Na **1ª verificação** o gatilho só marca o ponto de partida (não dispara para o que já
  existe), salvo `processar_existentes`. Em `sem_atividade`, sem essa opção, só entra quem
  virou inativo nos últimos 7 dias (não dispara para a base inteira).
- `ignorar_sem` pula registros com a coluna vazia (ex.: cliente sem e-mail).
- `filtro_coluna`/`filtro_valor` (modos `novo_registro` e `prazo`) restringem a um valor, ex.:
  `status = aberto`. Em `prazo`/`depois`, sem `processar_existentes`, só entra o que venceu
  o prazo nos últimos 7 dias.
- `janela_envio` (`09:00-20:00`) adia os disparos fora do horário.
- Mudou o que é vigiado (tabela, modo, colunas), o progresso recomeça; intervalo, janela e
  limite não reiniciam. O estado fica nas tabelas `gatilhos` e `gatilhos_vistos`.
- Rodar o fluxo à mão (▶ Rodar) usa o registro mais recente como amostra.
- Bancos: PostgreSQL, MySQL/MariaDB, SQL Server (`pip install 'capivara-cloud[bancos]'`) e
  SQLite (só arquivos dentro da pasta de dados). Hosts locais/privados seguem a regra de
  SSRF. Nomes de tabela/coluna são validados e citados; valores vão como parâmetros.

## Ações

| Tipo | Nome | Credencial | Observações |
| --- | --- | --- | --- |
| `http` | HTTP Request | `http` (opcional) | GET/POST/PUT/PATCH/DELETE, headers, corpo, Bearer/Basic/API key |
| `email` | E-mail (SMTP/IMAP) | `smtp` | Envia (HTML/anexos), testa, lista, lê, baixa anexos, move e marca lido/não lido |
| `excel` | Excel | — | Cria/lê `.xlsx` em `data/output` |
| `slack` | Slack | `slack` (opcional) | Webhook ou Bot token + canal |
| `teams` | Microsoft Teams | `teams` | Webhook do Teams |
| `google_sheets` | Google Sheets | `google_sheets` | OAuth refresh token |
| `telegram` | Telegram | `telegram` | Bot token + chat_id |
| `discord` | Discord | — | Webhook do Discord |
| `notion` | Notion | `notion` | Cria página em database |
| `airtable` | Airtable | `airtable` | Cria registro |
| `github` | GitHub | `github` | Cria issue |
| `stripe` | Stripe | `stripe` | Cria PaymentIntent |
| `openai` | OpenAI | `openai` | Chat Completions |
| `whatsapp` | WhatsApp Cloud | `whatsapp` | API oficial da Meta: template aprovado (com variáveis) ou texto livre dentro da janela de 24h |
| `banco_dados` | Banco de dados | `banco` | Consultar (SELECT com `?`), buscar registro, executar comando, listar tabelas e colunas |

### Microsoft 365 (Microsoft Graph)

| Tipo | Nome | O que faz |
| --- | --- | --- |
| `microsoft_graph_email` | Outlook — enviar e-mail | `sendMail` com HTML, CC/BCC e anexos |
| `microsoft_graph_teams` | Teams — mensagem em canal | Publica mensagem em `team_id`/`channel_id` |
| `microsoft_graph_calendar` | Outlook — criar evento | Cria evento com início/fim, fuso e participantes |
| `microsoft_graph_excel` | Excel Online — ler/escrever | Lê range, escreve range ou adiciona linhas |
| `microsoft_graph_onedrive` | OneDrive — arquivos | Lista, envia (texto/base64/arquivo local) e baixa |

Os cinco usam a credencial `microsoft_graph` e o fluxo client credentials
(`tenant_id` + `client_id` + `client_secret`). O campo `usuario` da credencial
(ou do nó) define o `/users/{usuario}`; sem ele o Graph usa `/me` quando o token
for delegado.

### Microsoft 365 — ampliação

| Tipo | Nome | O que faz |
| --- | --- | --- |
| `microsoft_graph_users` | Usuários do Entra ID | Listar, obter e criar usuários |
| `microsoft_graph_groups` | Grupos | Listar/criar grupos e gerenciar membros |
| `microsoft_graph_sharepoint` | SharePoint/OneDrive | Buscar sites, unidades e arquivos |
| `microsoft_graph_planner` | Planner | Listar e criar tarefas |
| `microsoft_graph_todo` | To Do | Listar listas e tarefas |
| `microsoft_webhook` | Webhook do Teams | Enviar card adaptativo sem credencial |

Os cinco primeiros também usam a credencial `microsoft_graph`.

## Git e Jira

| Tipo | Credencial | Ações |
| --- | --- | --- |
| `gitlab` | `bearer` | projetos, issues, merge requests e tags |
| `bitbucket` | `basic` | repositórios e pull requests |
| `github_issues` | `bearer` | listar, criar, comentar e fechar issues |
| `github_actions` | `bearer` | listar/disparar/cancelar runs |
| `git_release` | `bearer` | listar, criar, obter por tag e excluir releases |
| `jira` | `basic` | criar/buscar/obter issues, transicionar e comentar |

## Google Workspace

| Tipo | Credencial | Ações |
| --- | --- | --- |
| `google_drive` | Google (service account ou token) | listar, buscar, criar pasta, obter e excluir |
| `google_docs` | Google | criar, ler e substituir texto |
| `google_gmail` | Google | listar, ler, enviar, labels e rascunhos |
| `google_calendar` | Google | listar, criar, obter e excluir eventos |
| `google_tasks` | Google | listas e tarefas, criar/concluir/excluir |
| `google_contacts` | Google | listar, obter e criar contatos |
| `google_forms` | Google | criar formulário, obter e listar respostas |
| `google_bigquery` | Google | consultar SQL, datasets e jobs |

A credencial Google aceita `access_token`/`token` ou `service_account_json`
(com `escopo`).

## Produtividade e CRM

| Tipo | Credencial | Ações |
| --- | --- | --- |
| `zoom` | `bearer` | usuários e reuniões |
| `calendly` | `bearer` | listar, obter e criar eventos agendados |
| `pipedrive` | `api_token` | pessoas e deals |
| `hubspot` | `bearer` | contatos e deals |

## SAP Document AI

O conector `sap_document_ai` usa a **Document API** do SAP Document AI
(Document Information Extraction) com OAuth `client_credentials`. A credencial
pode ser montada manualmente ou a partir do service key do SAP BTP.

| Ação | Campos principais | O que faz |
| --- | --- | --- |
| `token` | `credencial` | Valida OAuth e devolve token mascarado no trace |
| `capacidades` | `credencial` | Lista tipos de documento/campos disponíveis |
| `listar_clientes` | `limite` | Lista clientes lógicos |
| `criar_cliente` | `cliente_id`, `nome_cliente` | Cria cliente lógico |
| `enviar_documento` | `arquivo` ou `arquivo_base64`, opções de extração | Envia e retorna o `id_job` |
| `consultar_job` | `id_job` | Consulta status/resultado |
| `extrair_documento` | arquivo + opções + `esperar`/`tentativas` | Envia e aguarda `DONE`/`FAILED` |
| `remover_cliente` | `id_cliente_remover` | Remove cliente lógico |

Campos de extração: `campos_cabecalho`, `campos_linha`, `schema_name`,
`schema_version`, `enriquecimento` e `opcoes` (objetos JSON/listas separadas por
vírgula). O arquivo pode vir de um caminho dentro do projeto/pasta de dados ou
de `arquivo_base64` (com `arquivo_nome`).

## SAP S/4HANA — Business Partner

O conector `sap_business_partner` usa o serviço OData oficial `API_BUSINESS_PARTNER`
do S/4HANA para fornecedores e clientes. O token **CSRF** é buscado sozinho (com os
cookies da mesma sessão) e o mandante vai em `sap-client`. Criar é *deep insert*
(BP + papéis + CNPJ/CPF + endereço + banco + extensão de fornecedor, tudo ou nada);
editar é por entidade (PATCH com `If-Match: *`).

| Ação | Campos | O que faz |
| --- | --- | --- |
| `buscar_parceiros` | `nome`, `cnpj`, `cpf`, `filtro`, `limite` | Busca por nome (contém) ou CNPJ/CPF (`BR1`/`BR2`) |
| `obter_parceiro` | `parceiro`, `expandir` | Dados do BP com filhos |
| `criar_fornecedor` / `criar_cliente` | `dados` | Papéis `FLVN00/FLVN01` ou `FLCU00/FLCU01`; `empresa`/`org_compras` estendem o fornecedor |
| `editar_parceiro` / `adicionar_papel` | `parceiro`, `dados`, `papel` | Dados gerais e papéis |
| `bloquear_fornecedor` / `desbloquear_fornecedor` | `parceiro` | Lançamentos e compras |
| `listar_enderecos` / `adicionar_endereco` / `editar_endereco` | `parceiro`, `endereco_id`, `dados` | Endereços (e-mail e telefone na criação) |
| `listar_contas_bancarias` / `adicionar_conta_bancaria` / `editar_conta_bancaria` / `remover_conta_bancaria` | `parceiro`, `conta_id`, `dados` | Bancos (id `0001`, `0002`… automático) |
| `adicionar_imposto` | `parceiro`, `dados` (`tipo`, `numero`) | CNPJ `BR1`, CPF `BR2`, IE `BR3`, IM `BR4` |
| `requisicao` | `metodo`, `caminho`, `dados` | Qualquer entidade do serviço |

No Brasil, `banco` é a chave do banco do S/4 (banco + agência). Agrupamento, papéis e
dados de empresa/compras dependem da configuração de cada S/4 — valide em homologação.

## Oracle Fusion — Fornecedores

O conector `oracle_fornecedores` usa a REST API do Oracle Fusion Cloud ERP
(`/fscmRestApi/resources/11.13.18.05`) para cadastrar e manter fornecedores.
O campo `dados` aceita os nomes da Oracle (`Supplier`, `AddressLine1`,
`PaymentTermsId`...) ou apelidos em português (`nome`, `cnpj`, `logradouro`,
`cidade`, `cep`, `unidade_negocio`, `numero_conta`...). Use
`{{ ultimo.json.SupplierId }}` para encadear o ID criado no passo anterior.

| Ação | Campos principais | O que faz |
| --- | --- | --- |
| `buscar_fornecedores` | `nome` (aceita `%`), `numero`, `cnpj`, `filtro` | Lista fornecedores (`q`) |
| `obter_fornecedor` | `fornecedor_id`, `expandir` | Dados com `addresses,sites,contacts` |
| `criar_fornecedor` / `editar_fornecedor` | `dados` (+ `fornecedor_id`) | POST / PATCH em `suppliers` |
| `inativar_fornecedor` | `fornecedor_id`, `data` | Grava `InactiveDate` (padrão: hoje) |
| `listar_enderecos` / `criar_endereco` / `editar_endereco` | `fornecedor_id`, `endereco_id`, `dados` | Endereços (`CountryCode` padrão `BR`) |
| `listar_sites` / `criar_site` / `editar_site` | `fornecedor_id`, `site_id`, `dados` | Sites; criar exige a BU de compras |
| `atribuir_site` | `fornecedor_id`, `site_id`, `dados` (`unidade_negocio`) | Libera o site para uma BU cliente |
| `listar_contatos` / `criar_contato` / `editar_contato` | `fornecedor_id`, `contato_id`, `dados` | Contatos |
| `criar_conta_bancaria` | `party_id`, `dados` (`numero_conta`, `banco_id`, `agencia_id`) | Conta externa com o fornecedor como dono |
| `vincular_conta` | `party_id`, `conta_id`, `site_id` opcional | Atribui a conta ao beneficiário de pagamento |
| `requisicao` | `metodo`, `caminho`, `dados` | Qualquer outro recurso relativo à API |

Os campos obrigatórios variam por release e configuração do ambiente — valide
os fluxos em homologação antes de produção.

## TOTVS — Fornecedores

O conector `totvs_fornecedores` usa a API padrão **Cliente/Fornecedor** da TOTVS
(`/api/crm/v1/customerVendor`, contrato `CustomerVendor` v2 do repositório
público `totvs/ttalk-standard-message`): Protheus 12.1.21+ (adapter `mats030`) e
RM 12.1.29+. O fornecedor é identificado por **código + loja** (`A2_COD`/`A2_LOJA`
no Protheus), unidos pelo `separador_id` da credencial (padrão `|`).

| Ação | Campos principais | O que faz |
| --- | --- | --- |
| `listar_fornecedores` | `pagina`, `por_pagina`, `filtro` (só RM) | GET `customerVendor/Vendor` |
| `obter_fornecedor` | `codigo`, `loja` | GET do fornecedor |
| `criar_fornecedor` | `codigo`, `loja`, `dados` | POST com `type="2"` (fornecedor) |
| `editar_fornecedor` | `codigo`, `loja`, `dados` | PUT só com o que muda |
| `inativar_fornecedor` / `ativar_fornecedor` | `codigo`, `loja` | `registerSituation` (A2_MSBLQL) |
| `excluir_fornecedor` | `codigo`, `loja` | DELETE (o ERP recusa se houver movimento) |
| `atualizar_endereco` | `dados` (`logradouro`, `numero`, `bairro`, `cep`, `cidade_codigo`, `uf`) | Endereço principal |
| `adicionar_conta_bancaria` | `dados` (`banco`, `agencia`, `conta`, `digito_conta`) | Lê as contas, acrescenta a nova (sem duplicar) e grava |
| `adicionar_contato` | `dados` (`nome`, `email`, `telefone`, `cargo`) | Acrescenta um contato |
| `requisicao` | `metodo`, `caminho`, `dados` | Qualquer outra rota REST |

`dados` aceita o JSON da TOTVS (`name`, `address`, `listOfBankingInformation`…)
ou apelidos em português (`nome`, `nome_fantasia`, `cnpj`, `cpf`,
`inscricao_estadual`, `logradouro`, `cep`, `cidade_codigo` (IBGE), `uf`, `email`,
`ddd`, `telefone`). Servidores TOTVS em rede interna exigem
`CAPIVARA_CLOUD_PERMITIR_REDE_LOCAL=true` (proteção contra SSRF). Os campos
obrigatórios dependem do dicionário (SX3) de cada cliente — valide em homologação.

## PushinPay (PIX)

O conector `pushinpay` usa a API da PushinPay (gateway PIX; fonte: repositório
oficial `Pushin-Pay/pushinpay-mcp-server`). Os valores do nó são em **reais**
(`25,90`) e viram centavos na chamada. Credencial: `{"token": "...", "sandbox": false}`.

| Ação | Campos | O que faz |
| --- | --- | --- |
| `criar_cobranca_pix` | `valor`, `descricao`, `webhook_url`, `split` | Cobrança com `qr_code` (copia-e-cola) e `qr_code_base64` — mín. R$ 0,50 |
| `consultar_transacao` | `id` | Status `created`/`paid`/`canceled` + `pago`; **1 consulta por minuto** por transação (o nó recusa antes disso) |
| `reembolsar` | `id` | Estorno (até 30 dias; não cancela assinatura) |
| `sacar_pix` | `valor`, `chave_pix`, `cpf_cnpj_recebedor` | Saque só para chave do **próprio titular** (mín. R$ 1,00) |
| `consultar_saldo` | — | `amount`/`blocked_balance` + `disponivel_reais`/`bloqueado_reais` |
| `criar_assinatura` / `listar_assinaturas` / `cancelar_assinatura` | `valor`, `frequencia`, `webhook_url` (obrigatório), `valor_promocional`, `cliente`, `split` | PIX recorrente |
| `criar_boleto` / `consultar_boleto` / `boletos_por_periodo` / `dados_boleto` / `cancelar_boleto` | `id`, `dados` | Boletos |
| `obter_conta` / `infracao_da_transacao` / `listar_infracoes` | `id`, `dados` | Conta destino de split e MED |
| `ler_webhook` | `dados` (= `{{ entrada }}` do gatilho Webhook) | Normaliza o aviso: `pago`, `valor_reais`, pagador, assinatura |
| `requisicao` | `metodo`, `caminho` (`/api/...`), `dados` | Qualquer outra rota |

Fluxo recomendado: **gatilho Webhook do Cloud** como `webhook_url` da cobrança →
`ler_webhook` → condição `pago`. Evite consultar em laço (a PushinPay pode bloquear
a conta). Termos de Uso, item 4.10: informe nos canais de venda que a PushinPay
atua exclusivamente como processadora de pagamentos.

## Funções Capivara

Cinco nós com as funções puras da biblioteca `capivara-rpa` (cópia em
`app/capivara/`). Todos usam `acao` + `entrada` (texto, data ou JSON; aceita
`{{ ultimo.json... }}`) e, conforme a ação, `parametro`, `parametro2`, `campo`,
`casas`, `formato` e `feriados_extras`. A saída é `{"acao", "resultado"}`; nas
datas vem também `resultado_br` (`dd/mm/aaaa`).

| Nó | Tipo | Ações |
| --- | --- | --- |
| Datas | `capivara_datas` | 43 — hoje/agora, formatar, por extenso, competência, somar dias/meses/anos/horas, diferenças, vencimento, início/fim de mês e semana, feriados nacionais (+ locais), dias úteis, 5º dia útil, duração legível |
| Números | `capivara_numeros` | 28 — converter `R$ 1.234,56`, formatar número/moeda/%/bytes/compacto, arredondar (comercial/bancário), percentuais, ratear sem perder centavos, juros, parcela Price, soma/média/mediana, por extenso |
| Variáveis e listas | `capivara_variaveis` | 35 — vazio/padrão, conversões seguras, `obter_valor`/`definir_valor` por caminho `a.b[0].c`, achatar/mesclar/comparar dicts, lotes, deduplicar, agrupar, ordenar, filtrar, somar campo |
| Texto: extrair e formatar | `capivara_texto` | 32 — extrair CPF/CNPJ/CEP/telefone/e-mail/URL/datas/valores, trecho entre marcadores, remover HTML, campos posicionais, snake/camel case, máscaras LGPD, similaridade |
| Documentos BR | `capivara_documentos` | 29 — CPF/CNPJ (validar, formatar, gerar), CEP, telefone, e-mail, PIS, placa e Mercosul, RENAVAM, cartão e bandeira, chave NF-e (+ dados), boleto (+ banco, valor e vencimento), tipo de chave Pix, UF por código IBGE |

Exemplo — quinto dia útil do mês do passo anterior:

```json
{"acao": "enesimo_dia_util_do_mes", "entrada": "{{ ultimo.json.data }}", "parametro": "5"}
```

## Lógica

| Tipo | Nome | O que faz |
| --- | --- | --- |
| `condicao` | Condição | Compara dois valores e escolhe `output_1`/`output_2` |
| `json` | JSON | Lê, monta ou transforma JSON |
| `espera` | Espera | Aguarda N segundos |
| `log` | Log | Registra uma mensagem no trace |
| `fim` | Fim | Encerra o fluxo |
| `variavel` | Variável | Define, consulta, remove ou lista variáveis em `contexto["vars"]` |
| `transformar` | Transformar | Texto, listas, datas, números, JSON, base64, SHA-256, UUID e conversões |

### Ações do bloco `email`

| Ação | Campos principais | Saída |
| --- | --- | --- |
| `enviar` | `para`, `assunto`, `corpo`, `html`, `anexos`, `cc`, `bcc` | `enviado`, `para`, `anexos` |
| `testar_conexao` | — | `smtp.ok` e `imap.ok` |
| `listar` | `pasta`, `limite` | `mensagens` (uid, assunto, de, data, lido) |
| `ler` | `uid`, `pasta` | `resumo`, `texto`, `html`, `anexos` (metadados) |
| `baixar_anexos` | `uid`, `pasta`, `marcar_lido` | arquivos gravados em `data/output/downloads` |
| `mover` | `uid`, `pasta`, `destino` | `movido` |
| `marcar_lido` / `marcar_nao_lido` | `uid`, `pasta` | `lido` |

### Ações do bloco `transformar`

- Texto: `texto_limpar`, `texto_acentos`, `texto_maiusculo`, `texto_minusculo`,
  `texto_titulo`, `texto_slug`, `texto_substituir`, `texto_regex`,
  `texto_dividir`, `texto_juntar`, `texto_truncar`.
- Listas: `lista_filtrar`, `lista_mapear`, `lista_ordenar`, `lista_agrupar`,
  `lista_somar`, `lista_contar`, `lista_distintos`, `lista_primeiro`,
  `lista_ultimo`.
- Datas: `data_agora`, `data_formatar`, `data_adicionar`, `data_diferenca`.
- Números: `numero_arredondar`, `numero_formatar`.
- JSON/dados: `json_parse`, `json_stringify`, `json_extrair`.
- Segurança/utilidades: `base64_codificar`, `base64_decodificar`,
  `hash_sha256`, `uuid`.
- Conversões: `converter_texto`, `converter_numero`, `converter_booleano`.

Use `{{ vars.nome }}` para consumir uma variável em qualquer campo de outro nó.

## Modelos de credencial

Os modelos prontos aparecem em `GET /api/credenciais/modelos` e no formulário de
credenciais. Exemplos:

### HTTP

```json
{
  "tipo": "bearer",
  "token": "seu-token"
}
```

Tipos aceitos: `bearer`, `basic` (`usuario`/`senha`) e `api_key`
(`nome`/`valor`).

### SMTP/IMAP

```json
{
  "host": "smtp.exemplo.com",
  "porta": 587,
  "usuario": "conta@exemplo.com",
  "senha": "sua-senha",
  "remetente": "Capivara Cloud <conta@exemplo.com>",
  "tls": true,
  "imap_host": "imap.exemplo.com",
  "imap_porta": 993,
  "imap_ssl": true
}
```

`imap_host`/`imap_porta`/`imap_ssl` são opcionais para envio, mas necessários
para `listar`, `ler`, `baixar_anexos`, `mover` e marcar lido.

### Microsoft Graph

```json
{
  "tenant_id": "00000000-0000-0000-0000-000000000000",
  "client_id": "00000000-0000-0000-0000-000000000000",
  "client_secret": "segredo",
  "usuario": "automacao@empresa.com"
}
```

### SAP Document AI

```json
{
  "client_id": "client-id-do-service-key",
  "client_secret": "client-secret-do-service-key",
  "token_url": "https://tenant.authentication.eu10.hana.ondemand.com/oauth/token",
  "api_url": "https://tenant.document-information-extraction.eu10.cs.sap.com"
}
```

`access_token`/`token` também são aceitos. URLs podem ser sobrescritas nos
campos `token_url` e `api_url` do nó.

### SAP S/4HANA

```json
{ "url": "https://meu-s4.empresa.com", "usuario": "COMM_USER", "senha": "segredo", "mandante": "100" }
```

Use um usuário de comunicação (Communication Arrangement do `API_BUSINESS_PARTNER`)
ou `token` OAuth.

### Oracle Fusion

```json
{
  "url": "https://seu-ambiente.fa.ocs.oraclecloud.com",
  "usuario": "usuario.integracao",
  "senha": "segredo",
  "versao": "11.13.18.05"
}
```

Com OAuth, informe `token` no lugar de `usuario`/`senha`.

### TOTVS (Protheus/RM)

```json
{
  "url": "http://servidor-protheus:8080/rest",
  "usuario": "admin",
  "senha": "segredo",
  "autenticacao": "basic",
  "tenant": "01,01",
  "separador_id": "|"
}
```

`autenticacao: "oauth2"` usa `/api/oauth2/v1/token`; `token` fixo também é aceito.
`tenant` (empresa,filial) vai no cabeçalho `tenantId`.

### PushinPay

```json
{ "token": "seu-token-pushinpay", "sandbox": false }
```

O token pode estar restrito a IPs no painel (erro `401 IP não configurado`).

### Google Sheets

```json
{
  "client_id": "....apps.googleusercontent.com",
  "client_secret": "....",
  "refresh_token": "...."
}
```

### Slack

```json
{
  "webhook_url": "https://hooks.slack.com/services/...",
  "bot_token": "",
  "canal": "#geral"
}
```

### Telegram

```json
{
  "bot_token": "123:ABC",
  "chat_id": "123456"
}
```

### Notion

```json
{
  "token": "secret_...",
  "database_id": "...."
}
```

### Airtable

```json
{
  "token": "pat...",
  "base_id": "app...",
  "tabela": "Clientes"
}
```

### GitHub

```json
{
  "token": "ghp_...",
  "repo": "capivara-rpa/capivara-cloud"
}
```

### Stripe

```json
{
  "secret_key": "sk_test_..."
}
```

### OpenAI

```json
{
  "api_key": "sk-...",
  "modelo": "gpt-4o-mini"
}
```

### WhatsApp Cloud

```json
{
  "token": "EAAG...",
  "phone_number_id": "123456789",
  "versao_api": "v23.0"
}
```

Use um token de **usuário do sistema** (System User) do Business Manager, que não expira.
Fora da janela de 24h desde a última mensagem do cliente, a Meta só aceita **template
aprovado** (`acao: template`, `template`, `idioma`, `parametros` um por linha para
`{{1}}`, `{{2}}`...). O número é normalizado para `55DDDNÚMERO` quando brasileiro.

### Banco de dados

```json
{
  "tipo": "postgresql",
  "host": "db.minhaloja.com.br",
  "porta": 5432,
  "banco": "loja",
  "usuario": "capivara_leitura",
  "senha": "segredo",
  "ssl": "prefer"
}
```

`tipo`: `postgresql`, `mysql`, `sqlserver` ou `sqlite` (`{"tipo": "sqlite", "arquivo":
"bancos/loja.db"}`, relativo à pasta de dados). Prefira um usuário só de leitura.

## Adicionar um conector

1. Adicione uma entrada em `CATALOGO` (`app/connectors.py`) com `tipo`,
   `categoria`, `campos` e, se precisar, `credencial_tipo`/`modelo_credencial`.
2. Implemente `_seu_conector(config)` retornando um `dict` com a saída do passo.
3. Registre o handler no `executar()` (`app/connectors.py`).
4. Adicione um teste em `tests/test_connectors.py`.
5. Atualize esta página e, se fizer sentido, proponha no repositório da
   comunidade.

## Convenções

- Use `_credencial(config.get("credencial"))` para buscar segredos.
- Use `resolver_template` no `config` antes de chamar o handler.
- Use `validar_url` em qualquer URL configurável.
- Levante `ValueError` com mensagem em português para erro de negócio.
- Devolva dados serializáveis em JSON.
- Nunca grave segredo no retorno do passo.
