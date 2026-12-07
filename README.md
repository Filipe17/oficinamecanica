# Oficina ERP (DevSystem PRIME)

Sistema de gestão para oficinas mecânicas — backend em **Python/Flask**, frontend em
**HTML + CSS + JavaScript puro** (sem frameworks), banco **SQLite** (desenvolvimento) e
**PostgreSQL** (produção, no Railway).

## Como rodar localmente

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install Flask==3.0.3 Werkzeug==3.0.3 sqlparse
python server.py
```

Acesse **http://localhost:5000** — login de teste: **`admin` / `admin123`**
(criado automaticamente no primeiro start; troque a senha em produção).

> Localmente o banco é SQLite (`database/banco.db`, criado sozinho). O `psycopg2-binary`
> do `requirements.txt` só é necessário com PostgreSQL; se ele não instalar na sua versão
> do Python, instale apenas os três pacotes acima.

## Módulos

| Área | O que tem |
|---|---|
| **Atendimento** | Clientes (com saldo a favor e pontos de fidelidade), veículos (histórico com KM), agendamentos, lembretes de revisão, NPS, histórico de comunicações, parabéns automático por e-mail |
| **Oficina** | Ordem de Serviço (lista e Kanban, filtro por mecânico, KM de entrada, checklist, fotos), orçamentos, garantias (alerta de vencimento no Dashboard), OS de retorno |
| **Estoque** | Produtos e variações, estoque, inventário, sugestão de compras, curva ABC, etiquetas, importação de XML (NF-e de compra e planilha de produtos) |
| **Financeiro** | Contas a receber/pagar, cobranças, Caixa (formas mistas, saldo do cliente, estorno), PDV, cheques, cartão, fluxo de caixa realizado e **projetado**, **conciliação bancária (OFX)**, DRE |
| **Comissões** | Por item da OS, liberadas na finalização ou **no recebimento** (configurável) |
| **Fiscal** | **NFC-e** (cupom das peças) e **NFS-e** (serviços) pelo provedor **BrasilNFe** |
| **Sistema** | Usuários e permissões por perfil, logs, configurações, backup diário com cópia por e-mail |

Perfis de acesso: administrador · gerente · mecanico · atendente · financeiro · caixa.

## Testes automáticos

```bash
pip install pytest
python -m pytest
```

Os testes usam um banco SQLite **temporário**, criado do zero e apagado no fim: o `database/banco.db`
e o PostgreSQL de produção não são tocados. O SysAdmin é simulado por um servidor local (sem internet).

| Arquivo | Assunto |
|---------|---------|
| `tests/test_situacao.py` | Mensalidade: aviso, bloqueio (423), rotas que continuam livres, SysAdmin fora do ar (7 dias) e o vínculo da chave (apagar/trocar a chave ou o endereço trava) |
| `tests/test_suporte.py` | Suporte ao Sistema: status, abrir/responder/encerrar OS, resumo do menu e erros do painel |
| `tests/test_restauracao.py` | Restauração de backup: aceita o formato do backup e recusa qualquer outro comando |

Rode antes de publicar mudanças em `api/suporte.py` ou na tela de bloqueio (`static/js/app.js`).
Mudanças na API de integração precisam combinar com o SysAdmin, que tem os testes do outro lado
(`tests/test_integracao_contrato.py` de lá).

## Estrutura

```
├── server.py              # Ponto de entrada Flask: segurança da sessão, rotas e páginas
├── database/database.py   # Acesso ao banco (SQLite/PostgreSQL) + criação e migração do schema
├── api/                   # Blueprints REST (rotas → regras → banco), um arquivo por módulo
│   ├── brasilnfe.py       # Cliente da API da BrasilNFe (NFC-e, NF-e, NFS-e, cancelamento)
│   ├── comissoes.py       # Situação de pagamento da OS e liberação de comissões
│   ├── conta_cliente.py   # Saldo a favor (conta corrente) do cliente
│   ├── conciliacao.py     # Importação de extrato OFX e conciliação
│   ├── fidelidade.py      # Programa de pontos
│   └── ...                # clientes, ordem_servico, financeiro, caixa, estoque, nfe etc.
├── pages/                 # HTML de cada tela
├── static/css, static/js  # Estilos e scripts de cada tela (app.js = base comum)
├── static/modelos/        # Modelos para download (ex.: planilha XML de produtos)
├── scripts/sql/           # Scripts SQL de manutenção, rodados à mão (ver LEIA-ME)
├── tests/                 # Testes automáticos (pytest)
└── melhorias_futuras.md   # Roadmap com o status de cada melhoria
```

O schema é criado e atualizado sozinho em toda inicialização (`init_db` +
`_migrar_colunas`): colunas e tabelas novas entram sem apagar dados.

---

## Deploy no Railway

O projeto já vem pronto: `Procfile` (gunicorn), porta via `$PORT` e PostgreSQL
detectado pela `DATABASE_URL`.

1. **New Project → Deploy from GitHub repo** e escolha o repositório.
2. **New → Database → Add PostgreSQL** (cria a `DATABASE_URL`). Não use SQLite no
   Railway: o disco é apagado a cada deploy.
3. Em **Variables**, defina:

| Variável | Obrigatória | Valor |
|---|---|---|
| `SECRET_KEY` | **sim** | Texto longo e aleatório (`python -c "import secrets; print(secrets.token_hex(32))"`). Sem ela o sistema gera uma chave temporária e todos precisam entrar de novo a cada deploy. |
| `BACKUP_DIR` | não | Pasta de um **Volume** do Railway, para os backups do servidor sobreviverem aos deploys. |
| `SESSION_COOKIE_SECURE` | não | `1` (padrão no Railway) = cookie só por HTTPS. Use `0` apenas se acessar sem HTTPS. |
| `BRASILNFE_TOKEN` | não | Token da BrasilNFe (alternativa a colar em Configurações). |
| `RESEND_API_KEY` + `EMAIL_FROM` | para "Esqueci a senha" | Envio do código de recuperação pelo Resend. Alternativa: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`. (A recuperação de senha usa estas variáveis, não o SMTP da tela Configurações.) |

`DATABASE_URL` e `PORT` são fornecidas pelo Railway. Depois do primeiro acesso,
**troque a senha do `admin`**.

## Configuração inicial (tela Configurações)

- **Dados da empresa** — nome, CNPJ, IE, endereço, regime tributário, logo.
- **Email (SMTP)** — necessário para parabéns, cobranças e backup por e-mail.
- **Provedor fiscal — BrasilNFe** — token da empresa e valores fiscais padrão (CSOSN/CST,
  PIS/COFINS, CFOP). Certificado A1 e CSC ficam no painel da BrasilNFe. Comece com os
  ambientes de NFC-e e NFS-e em **Homologação**; cada produto precisa de **NCM** e cada
  serviço do **código LC 116**; informe o **código IBGE** do município na seção NFS-e.
  Confirme os valores fiscais com o contador.
- **Backup** — ative o **envio diário por e-mail** e informe quem recebe: é a cópia que
  fica fora do servidor. Teste com "Enviar backup por e-mail agora".
- **Modo de Operação** — caixa completo ou sem caixa, comissão na finalização ou no
  recebimento, programa de fidelidade.

## Segurança

- Sessão assinada com `SECRET_KEY`; cookie `HttpOnly` + `SameSite=Lax` (e `Secure` no Railway).
- Login do sistema e do Caixa bloqueiam por 15 min após 5 erros (usuário + IP) ou 20 (IP).
- Senhas, tokens e certificados nunca são devolvidos ao navegador (aparecem mascarados).

## Backup e restauração

- Backup automático todo dia às 23h (Brasília), mantendo os últimos 7 no servidor, com
  envio compactado (`.sql.gz`) por e-mail quando configurado.
- Restaurar: Configurações → Backup → **Restaurar de arquivo** (aceita `.sql` e `.sql.gz`).
  Antes de restaurar, o sistema gera um backup de segurança dos dados atuais.
- A restauração só aceita arquivos com os comandos que o próprio backup gera (`DELETE`/`INSERT` das
  tabelas do sistema e o acerto das sequências). Qualquer outro comando recusa o arquivo inteiro antes de
  mexer em algo (e fica no log). A restauração é **tudo ou nada**: se um comando falhar, nada muda.
- Restaurar **substitui** os dados: cada tabela volta exatamente ao que estava no backup.
- Os backups automáticos do PostgreSQL do próprio Railway (aba do banco → Backups) são
  uma camada extra recomendada.
