# Modelos da comunidade: como contribuir com uma ficha

Um modelo do Capivara Cloud é uma **ficha**: um arquivo JSON que descreve a situação
(ex.: "aniversário do pet"), de onde vêm os dados, quando dispara e o que mandar. O Cloud
transforma a ficha em fluxos prontos para e-mail e WhatsApp (ou Teams e Slack, quando o
aviso é para a equipe). Não precisa saber Python.

## Passo a passo

1. Copie `docs/fichas_exemplo/aniversario-pet.json` para `app/fichas_comunidade/<seu-id>.json`.
2. Ajuste os campos (tabela abaixo) e escreva **pelo menos 7 frases** de como alguém pediria
   isso. Elas ensinam o "O que você quer automatizar?" a encontrar o seu modelo.
3. Rode `python -m app.comunidade validar` e `pytest tests/test_comunidade.py`.
4. Abra o pull request. O CI valida de novo.

## Campos

| Campo | O que é |
|---|---|
| `id` | Minúsculas e hífens, único (`aniversario-pet`). |
| `area` | Uma das áreas do menu Modelos (ex.: `Saúde e serviços`, `Vendas e e-commerce`). |
| `titulo`, `descricao` | O que aparece no cartão. |
| `tabela` | `["padrão", "Rótulo"]` da tabela que o cliente vai escolher. |
| `gatilho` | `{"modo": "novo"}`, `{"modo": "alterado", "status": "enviado"}`, `{"modo": "prazo", "quando": "antes", "quantidade": 3, "unidade": "dias", "data": ["vencimento", "Coluna do vencimento"]}` ou `{"modo": "agenda", "frequencia": "diario\|semanal\|mensal", "dia": ..., "hora": "09:00"}`. |
| `colunas` | Colunas extras: `[["coluna_x", "Rótulo", "padrão"]]`. Use `[coluna_x]` nas mensagens. |
| `assunto`, `mensagem` | Texto do e-mail. Marcadores: `[nome]`, `[id]`, `[data]`, `[link]`, `[loja]`, `[coluna_x]`. |
| `whatsapp` | `["nome_do_template", "UTILITY\|MARKETING", "corpo com {{1}}", ["[nome]", ...]]`. Mensagem iniciada pela empresa fora das 24h só com template aprovado pela Meta. |
| `publico` | `cliente` (e-mail/WhatsApp) ou `equipe` (Teams/Slack). |
| `contato` | `direto` (nome/e-mail/telefone na própria tabela) ou `cliente` (busca na tabela de clientes). |
| `passo` | Frase curta do disparo, para o cartão. |
| `frases` | 7+ pedidos do jeito que as pessoas falam ("mandar zap...", "avisar o cliente quando..."). |
| `autor` | Seu usuário no GitHub. |

## Cuidados

- Nada de dados reais de clientes nas mensagens ou exemplos.
- Promoções e informativos são **marketing**: no fluxo, marque "Mensagem de marketing" para
  respeitar o descadastro (LGPD).
