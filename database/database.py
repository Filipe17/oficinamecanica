"""
database.py — Camada de acesso ao banco de dados.

Objetivo:
    Centralizar TODA a comunicação com o banco. As regras de negócio (api/*.py)
    nunca abrem conexões diretamente: elas chamam as funções daqui.

Suporte a dois bancos, escolhido por variável de ambiente DB_ENGINE:
    - "sqlite"    -> desenvolvimento local (arquivo database/banco.db)
    - "postgres"  -> produção (usa DATABASE_URL ou variáveis PG*)

Como a sintaxe de placeholders difere (SQLite usa "?", PostgreSQL usa "%s"),
a função query() traduz automaticamente o "?" para o placeholder correto.
Assim o resto do sistema escreve SQL sempre com "?".
"""

import os
import re
import sqlite3
from datetime import datetime

# -------------------------------------------------------------------------
# Configuração do motor de banco
# -------------------------------------------------------------------------
# O motor é escolhido por DB_ENGINE. Se ele não for definido mas existir uma
# DATABASE_URL no ambiente (padrão do Railway/Heroku ao adicionar Postgres),
# assumimos PostgreSQL automaticamente. Caso contrário, SQLite (dev local).
DB_ENGINE = (
    os.getenv("DB_ENGINE")
    or ("postgres" if os.getenv("DATABASE_URL") else "sqlite")
).lower()

# Caminho do arquivo SQLite (relativo a este arquivo)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SQLITE_PATH = os.path.join(BASE_DIR, "banco.db")

# psycopg2 só é importado se realmente for usar PostgreSQL (evita dependência
# obrigatória no ambiente de desenvolvimento).
if DB_ENGINE == "postgres":
    import psycopg2
    import psycopg2.extras


# -------------------------------------------------------------------------
# Conexão
# -------------------------------------------------------------------------
def get_connection():
    """Abre e retorna uma nova conexão de acordo com o motor configurado."""
    if DB_ENGINE == "postgres":
        dsn = os.getenv("DATABASE_URL")
        if dsn:
            return psycopg2.connect(dsn)
        return psycopg2.connect(
            host=os.getenv("PGHOST", "localhost"),
            port=os.getenv("PGPORT", "5432"),
            dbname=os.getenv("PGDATABASE", "oficina"),
            user=os.getenv("PGUSER", "postgres"),
            password=os.getenv("PGPASSWORD", ""),
        )
    # SQLite (padrão)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row          # permite acessar colunas por nome
    conn.execute("PRAGMA foreign_keys = ON")  # respeita chaves estrangeiras
    return conn


def _translate(sql: str) -> str:
    """Converte placeholders '?' para o formato do PostgreSQL ('%s')."""
    if DB_ENGINE == "postgres":
        return sql.replace("?", "%s")
    return sql


def _dict_cursor(conn):
    """Retorna um cursor que devolve linhas como dicionários."""
    if DB_ENGINE == "postgres":
        return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    return conn.cursor()


# -------------------------------------------------------------------------
# Carimbo de última atualização (coluna atualizado_em)
# -------------------------------------------------------------------------
# Tabelas principais que guardam quando cada registro foi gravado pela última
# vez. O carimbo é posto aqui, num lugar só, em todo INSERT e UPDATE dessas
# tabelas — assim nenhuma tela ou rotina esquece de atualizá-lo.
TABELAS_COM_ATUALIZACAO = ("clientes", "veiculos", "ordens_servico", "financeiro",
                           "agendamentos", "produtos", "servicos")
_RE_UPDATE = re.compile(r"^\s*UPDATE\s+(\w+)\s+SET\s+", re.IGNORECASE)
_RE_INSERT = re.compile(r"^\s*INSERT\s+INTO\s+(\w+)\s*\(", re.IGNORECASE)
_RE_VALUES = re.compile(r"\bVALUES\s*\(", re.IGNORECASE)


def _carimbar_atualizacao(sql, params):
    """
    Em INSERT/UPDATE de uma tabela de TABELAS_COM_ATUALIZACAO, acrescenta
    atualizado_em = agora. Não mexe se o SQL já cita atualizado_em, nem em
    INSERT sem uma única lista VALUES (...).
    """
    if "atualizado_em" in sql.lower():
        return sql, params
    m = _RE_UPDATE.match(sql)
    if m and m.group(1).lower() in TABELAS_COM_ATUALIZACAO:
        return sql[:m.end()] + "atualizado_em=?, " + sql[m.end():], (now(),) + tuple(params or ())
    m = _RE_INSERT.match(sql)
    if m and m.group(1).lower() in TABELAS_COM_ATUALIZACAO:
        valores = list(_RE_VALUES.finditer(sql))
        if len(valores) == 1:
            v = valores[0]
            sql = sql[:v.end()] + "?, " + sql[v.end():]
            sql = sql[:m.end()] + "atualizado_em, " + sql[m.end():]
            return sql, (now(),) + tuple(params or ())
    return sql, params


# -------------------------------------------------------------------------
# Funções utilitárias de consulta
# -------------------------------------------------------------------------
def query(sql, params=(), fetchone=False, commit=False):
    """
    Executa um SQL e retorna o resultado como lista de dicionários (ou 1 dict).

    - fetchone=True  -> retorna apenas a primeira linha (ou None)
    - commit=True    -> confirma a transação (INSERT/UPDATE/DELETE)

    Para INSERT, retorna o ID gerado (lastrowid no SQLite / RETURNING no PG
    quando aplicável) através da chave especial "_lastid".
    """
    if commit:
        sql, params = _carimbar_atualizacao(sql, params)
    conn = get_connection()
    try:
        cur = _dict_cursor(conn)
        sql_final = _translate(sql)

        # No PostgreSQL não existe lastrowid: para recuperar o ID gerado em um
        # INSERT, anexamos "RETURNING id" e lemos o valor antes do commit.
        eh_insert = sql.lstrip().upper().startswith("INSERT")
        usa_returning = (
            commit and DB_ENGINE == "postgres"
            and eh_insert and "RETURNING" not in sql.upper()
        )
        if usa_returning:
            sql_final = sql_final.rstrip().rstrip(";") + " RETURNING id"

        cur.execute(sql_final, params)

        result = None
        if commit:
            last_id = None
            if DB_ENGINE == "sqlite":
                last_id = cur.lastrowid
            elif usa_returning:
                linha = cur.fetchone()
                if linha:
                    # RealDictCursor devolve dict; garante pegar a coluna "id".
                    last_id = linha["id"] if isinstance(linha, dict) else linha[0]
            conn.commit()
            result = {"_lastid": last_id, "rowcount": cur.rowcount}
        else:
            rows = cur.fetchall()
            # Normaliza para list[dict] em qualquer motor
            data = [dict(r) for r in rows]
            result = data[0] if (fetchone and data) else (None if fetchone else data)

        cur.close()
        return result
    finally:
        conn.close()


def now():
    """Data/hora atual em formato ISO — usado para carimbos de criação."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# -------------------------------------------------------------------------
# Criação do schema (idempotente)
# -------------------------------------------------------------------------
# Observação: usamos tipos compatíveis com SQLite e PostgreSQL.
# AUTOINCREMENT do SQLite vira SERIAL no PostgreSQL; para manter simples e
# portável, usamos INTEGER PRIMARY KEY (SQLite) / SERIAL (PG) via ajuste.
def _pk():
    return "SERIAL PRIMARY KEY" if DB_ENGINE == "postgres" else "INTEGER PRIMARY KEY AUTOINCREMENT"


SCHEMA = None  # construído em init_db() para poder injetar o tipo de PK


def init_db():
    """Cria todas as tabelas caso ainda não existam e insere dados iniciais."""
    pk = _pk()
    stmts = [
        # ---------------- Usuários / acesso ----------------
        f"""CREATE TABLE IF NOT EXISTS usuarios (
            id {pk},
            nome TEXT NOT NULL,
            usuario TEXT,                  -- nome de login (ex.: "admin")
            email TEXT UNIQUE NOT NULL,
            senha_hash TEXT NOT NULL,
            perfil TEXT NOT NULL DEFAULT 'atendente',  -- administrador, gerente, mecanico, atendente, financeiro, caixa
            ativo INTEGER NOT NULL DEFAULT 1,
            criado_em TEXT
        )""",

        # Códigos de recuperação de senha ("Esqueci a senha")
        f"""CREATE TABLE IF NOT EXISTS recuperacao_senha (
            id {pk},
            usuario_id INTEGER REFERENCES usuarios(id),
            codigo_hash TEXT NOT NULL,       -- código de 6 dígitos (guardado com hash)
            expira_em TEXT NOT NULL,
            tentativas INTEGER DEFAULT 0,    -- tentativas erradas
            usado INTEGER DEFAULT 0,         -- 1 = já usado ou substituído
            criado_em TEXT
        )""",

        # ---------------- Clientes ----------------
        f"""CREATE TABLE IF NOT EXISTS clientes (
            id {pk},
            tipo TEXT DEFAULT 'PF',            -- PF ou PJ
            cpf_cnpj TEXT,
            nome TEXT NOT NULL,
            telefone TEXT,
            whatsapp TEXT,
            email TEXT,
            cep TEXT,
            endereco TEXT,
            numero TEXT,
            bairro TEXT,
            cidade TEXT,
            estado TEXT,
            observacoes TEXT,
            criado_em TEXT
        )""",

        # ---------------- Veículos ----------------
        f"""CREATE TABLE IF NOT EXISTS veiculos (
            id {pk},
            cliente_id INTEGER REFERENCES clientes(id),
            marca TEXT,
            modelo TEXT,
            ano TEXT,
            motor TEXT,
            combustivel TEXT,
            placa TEXT,
            renavam TEXT,
            cor TEXT,
            quilometragem INTEGER DEFAULT 0,
            chassi TEXT,
            criado_em TEXT
        )""",

        # ---------------- Fornecedores ----------------
        f"""CREATE TABLE IF NOT EXISTS fornecedores (
            id {pk},
            nome TEXT NOT NULL,
            cnpj TEXT,
            telefone TEXT,
            email TEXT,
            criado_em TEXT
        )""",

        # ---------------- Serviços ----------------
        f"""CREATE TABLE IF NOT EXISTS servicos (
            id {pk},
            descricao TEXT NOT NULL,
            tempo_medio TEXT,
            valor REAL DEFAULT 0,
            garantia TEXT,
            categoria TEXT,
            criado_em TEXT
        )""",

        # ---------------- Produtos ----------------
        f"""CREATE TABLE IF NOT EXISTS produtos (
            id {pk},
            codigo TEXT,
            codigo_barras TEXT,
            nome TEXT NOT NULL,
            categoria TEXT,
            marca TEXT,
            fornecedor_id INTEGER REFERENCES fornecedores(id),
            localizacao TEXT,
            preco_compra REAL DEFAULT 0,
            preco_venda REAL DEFAULT 0,
            estoque_atual REAL DEFAULT 0,
            estoque_minimo REAL DEFAULT 0,
            estoque_maximo REAL DEFAULT 0,
            ncm TEXT,
            cfop TEXT,
            cest TEXT,
            ean TEXT,
            criado_em TEXT
        )""",

        # ---------------- Movimentações de estoque ----------------
        f"""CREATE TABLE IF NOT EXISTS estoque_mov (
            id {pk},
            produto_id INTEGER REFERENCES produtos(id),
            tipo TEXT NOT NULL,               -- entrada, saida, ajuste, transferencia
            quantidade REAL NOT NULL,
            saldo_apos REAL,
            origem TEXT,                      -- xml, os, pdv, manual...
            documento TEXT,
            usuario_id INTEGER,
            criado_em TEXT
        )""",

        # ---------------- Ordens de Serviço ----------------
        f"""CREATE TABLE IF NOT EXISTS ordens_servico (
            id {pk},
            numero TEXT,
            cliente_id INTEGER REFERENCES clientes(id),
            veiculo_id INTEGER REFERENCES veiculos(id),
            mecanico_id INTEGER REFERENCES usuarios(id),
            data TEXT,
            previsao TEXT,
            status TEXT DEFAULT 'aberta',
            problema TEXT,
            diagnostico TEXT,
            horas_trabalhadas REAL DEFAULT 0,
            garantia TEXT,
            observacoes TEXT,
            eh_orcamento INTEGER DEFAULT 0,   -- 1 = orçamento, 0 = OS
            desconto REAL DEFAULT 0,
            total REAL DEFAULT 0,
            criado_em TEXT
        )""",

        # Itens da OS (produtos e serviços)
        f"""CREATE TABLE IF NOT EXISTS os_itens (
            id {pk},
            os_id INTEGER REFERENCES ordens_servico(id),
            tipo TEXT NOT NULL,               -- produto ou servico
            referencia_id INTEGER,            -- produto_id ou servico_id
            descricao TEXT,
            quantidade REAL DEFAULT 1,
            valor_unitario REAL DEFAULT 0,
            subtotal REAL DEFAULT 0
        )""",

        # ---------------- Financeiro ----------------
        f"""CREATE TABLE IF NOT EXISTS financeiro (
            id {pk},
            tipo TEXT NOT NULL,               -- receber ou pagar
            descricao TEXT,
            cliente_id INTEGER,
            fornecedor_id INTEGER,
            os_id INTEGER,
            valor REAL DEFAULT 0,
            valor_pago REAL DEFAULT 0,
            vencimento TEXT,
            pago_em TEXT,
            forma_pagamento TEXT,             -- pix, cartao, dinheiro, boleto, cheque, carne
            status TEXT DEFAULT 'aberto',     -- aberto, pago, atrasado
            juros REAL DEFAULT 0,
            multa REAL DEFAULT 0,
            criado_em TEXT
        )""",

        # ---------------- PDV: caixa e vendas ----------------
        f"""CREATE TABLE IF NOT EXISTS caixa (
            id {pk},
            usuario_id INTEGER,
            valor_abertura REAL DEFAULT 0,
            valor_fechamento REAL,
            aberto_em TEXT,
            fechado_em TEXT,
            status TEXT DEFAULT 'aberto'      -- aberto, fechado
        )""",

        f"""CREATE TABLE IF NOT EXISTS vendas (
            id {pk},
            caixa_id INTEGER REFERENCES caixa(id),
            cliente_id INTEGER,
            usuario_id INTEGER,
            total REAL DEFAULT 0,
            desconto REAL DEFAULT 0,
            forma_pagamento TEXT,
            criado_em TEXT
        )""",

        f"""CREATE TABLE IF NOT EXISTS venda_itens (
            id {pk},
            venda_id INTEGER REFERENCES vendas(id),
            produto_id INTEGER,
            descricao TEXT,
            quantidade REAL DEFAULT 1,
            valor_unitario REAL DEFAULT 0,
            subtotal REAL DEFAULT 0
        )""",

        # Movimentações de caixa (sangria / suprimento)
        f"""CREATE TABLE IF NOT EXISTS caixa_mov (
            id {pk},
            caixa_id INTEGER REFERENCES caixa(id),
            tipo TEXT,                        -- sangria, suprimento
            valor REAL,
            motivo TEXT,
            criado_em TEXT
        )""",

        # ---------------- Caixa: recebimentos de OS/orçamento ----------------
        # Um recebimento por cobrança (financeiro). Nunca é apagado: estorno
        # muda o status e grava quem/quando/por quê.
        f"""CREATE TABLE IF NOT EXISTS caixa_pagamentos (
            id {pk},
            caixa_id INTEGER REFERENCES caixa(id),
            financeiro_id INTEGER REFERENCES financeiro(id),
            os_id INTEGER,
            cliente_id INTEGER,
            usuario_id INTEGER,
            valor_total REAL DEFAULT 0,
            troco REAL DEFAULT 0,
            status TEXT DEFAULT 'pago',       -- pago, estornado
            documento_fiscal TEXT,            -- número/chave, quando houver
            criado_em TEXT,
            estornado_por INTEGER,
            estornado_em TEXT,
            motivo_estorno TEXT
        )""",

        # Formas usadas em cada recebimento (permite pagamento misto).
        # Sem dados sensíveis de cartão: só modalidade, bandeira e parcelas.
        f"""CREATE TABLE IF NOT EXISTS caixa_pagamento_formas (
            id {pk},
            pagamento_id INTEGER REFERENCES caixa_pagamentos(id),
            forma TEXT,                       -- dinheiro, pix, debito, credito, transferencia, outros
            valor REAL DEFAULT 0,
            valor_recebido REAL,              -- dinheiro: quanto o cliente entregou
            parcelas INTEGER DEFAULT 1,
            bandeira TEXT,
            taxa REAL DEFAULT 0,
            valor_liquido REAL,
            confirmado_por INTEGER,           -- pix/transferência: quem confirmou
            observacao TEXT
        )""",

        # ---------------- Importações XML ----------------
        f"""CREATE TABLE IF NOT EXISTS xml_importacoes (
            id {pk},
            chave TEXT,
            fornecedor TEXT,
            qtd_produtos INTEGER,
            valor_total REAL,
            criado_em TEXT
        )""",

        # ---------------- Logs ----------------
        f"""CREATE TABLE IF NOT EXISTS logs (
            id {pk},
            usuario_id INTEGER,
            acao TEXT,
            detalhe TEXT,
            criado_em TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS permissoes (
            id {pk},
            perfil TEXT NOT NULL,
            modulo TEXT NOT NULL,
            nivel INTEGER DEFAULT 0
        )""",
        f"""CREATE TABLE IF NOT EXISTS configuracoes (
            id {pk},
            chave TEXT UNIQUE,
            valor TEXT
        )""",
        # ---------------- Comissões ----------------
        f"""CREATE TABLE IF NOT EXISTS cobrancas_historico (
            id {pk},
            financeiro_id INTEGER REFERENCES financeiro(id),
            canal TEXT NOT NULL,        -- whatsapp, email, ligacao, manual
            mensagem TEXT,
            usuario_id INTEGER REFERENCES usuarios(id),
            criado_em TEXT
        )""",

        f"""CREATE TABLE IF NOT EXISTS os_checklist (
            id {pk},
            os_id INTEGER NOT NULL REFERENCES ordens_servico(id),
            item TEXT NOT NULL,          -- nome do item inspecionado
            grupo TEXT,                  -- grupo: Lataria, Pneus, Elétrica, etc.
            status TEXT DEFAULT 'ok',    -- ok | avariado | nao_verificado
            obs TEXT,                    -- observação específica do item
            criado_em TEXT
        )""",

        f"""CREATE TABLE IF NOT EXISTS nps_pesquisas (
            id {pk},
            os_id INTEGER REFERENCES ordens_servico(id),
            cliente_id INTEGER REFERENCES clientes(id),
            token TEXT UNIQUE NOT NULL,    -- token único para o link da pesquisa
            nota INTEGER,                  -- 0-10 (NULL = ainda não respondeu)
            comentario TEXT,
            respondido_em TEXT,
            enviado_em TEXT,
            canal TEXT DEFAULT 'email',    -- email | whatsapp
            criado_em TEXT
        )""",

        f"""CREATE TABLE IF NOT EXISTS os_fotos (
            id {pk},
            os_id INTEGER NOT NULL REFERENCES ordens_servico(id),
            dados TEXT NOT NULL,       -- imagem em base64 (data:image/jpeg;base64,...)
            descricao TEXT,            -- ex: "Para-choque dianteiro", "Lateral esquerda"
            criado_em TEXT
        )""",

        # Aparelhos inscritos para receber notificações push (um por navegador)
        f"""CREATE TABLE IF NOT EXISTS push_inscricoes (
            id {pk},
            usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
            endpoint TEXT UNIQUE NOT NULL,
            p256dh TEXT NOT NULL,
            auth TEXT NOT NULL,
            navegador TEXT,
            criado_em TEXT,
            ultimo_envio TEXT
        )""",

        # Assinatura digital do cliente na OS (no balcão ou por link no celular).
        # Guarda o resumo do que foi assinado (itens e total) para provar o
        # conteúdo mesmo que a OS mude depois, e o hash SHA-256 desse resumo.
        f"""CREATE TABLE IF NOT EXISTS os_assinaturas (
            id {pk},
            os_id INTEGER NOT NULL REFERENCES ordens_servico(id),
            token TEXT UNIQUE,         -- link público para assinar no celular
            status TEXT DEFAULT 'pendente',   -- pendente | assinada
            nome TEXT,                 -- nome de quem assinou
            documento TEXT,            -- CPF/RG (opcional)
            imagem TEXT,               -- assinatura em PNG (data:image/png;base64,...)
            resumo TEXT,               -- JSON com itens e total no momento da assinatura
            total_assinado REAL,
            hash TEXT,                 -- SHA-256 do resumo
            origem TEXT,               -- balcao | link
            ip TEXT,
            navegador TEXT,
            usuario_id INTEGER,        -- quem gerou o link / colheu no balcão
            criado_em TEXT,
            assinado_em TEXT
        )""",

        f"""CREATE TABLE IF NOT EXISTS clientes_comunicacoes (
            id {pk},
            cliente_id INTEGER NOT NULL REFERENCES clientes(id),
            canal TEXT NOT NULL,   -- ligacao | whatsapp | email | visita | outro
            assunto TEXT,
            descricao TEXT,
            usuario_id INTEGER REFERENCES usuarios(id),
            criado_em TEXT
        )""",

        f"""CREATE TABLE IF NOT EXISTS lembretes_revisao (
            id {pk},
            cliente_id INTEGER REFERENCES clientes(id),
            veiculo_id INTEGER REFERENCES veiculos(id),
            os_id INTEGER REFERENCES ordens_servico(id),
            data_ultima_os TEXT,          -- data da OS que originou o lembrete
            data_prevista TEXT,           -- data calculada para próxima revisão
            intervalo_dias INTEGER DEFAULT 180,  -- padrão 6 meses
            status TEXT DEFAULT 'pendente',  -- pendente | enviado | agendado | dispensado
            canal_envio TEXT,             -- whatsapp | email | manual
            enviado_em TEXT,
            obs TEXT,
            criado_em TEXT
        )""",

        f"""CREATE TABLE IF NOT EXISTS comissoes (
            id {pk},
            usuario_id INTEGER,               -- profissional que recebe (mecânico da OS)
            origem TEXT,                      -- 'os' ou 'venda'
            origem_id INTEGER,                -- id da OS ou da venda
            os_item_id INTEGER,               -- item que gerou (quando origem='os')
            base_calculo REAL DEFAULT 0,      -- valor sobre o qual incidiu
            percentual REAL DEFAULT 0,        -- % aplicada
            valor REAL DEFAULT 0,             -- comissão calculada
            criado_em TEXT
        )""",
        # ---------------- Notas Fiscais (NF-e / NFS-e) ----------------
        # Cada OS pode gerar até duas notas: NF-e (itens produto) e NFS-e
        # (itens serviço). O XML/PDF e o protocolo vêm do gateway externo.
        f"""CREATE TABLE IF NOT EXISTS notas_fiscais (
            id {pk},
            os_id INTEGER REFERENCES ordens_servico(id),
            tipo TEXT NOT NULL,               -- 'nfe' (produtos) ou 'nfse' (serviços)
            ambiente TEXT DEFAULT 'homologacao', -- homologacao ou producao
            numero TEXT,                      -- número da nota (retornado pelo gateway)
            serie TEXT,
            chave TEXT,                       -- chave de acesso (NF-e) / código de verificação (NFS-e)
            protocolo TEXT,                   -- protocolo de autorização
            status TEXT DEFAULT 'pendente',   -- pendente, processando, autorizada, rejeitada, cancelada, erro
            valor REAL DEFAULT 0,             -- valor total da nota
            mensagem TEXT,                    -- mensagem de erro/rejeição do gateway (quando houver)
            ref_externa TEXT,                 -- id da nota no gateway (para consultar status depois)
            xml TEXT,                         -- XML autorizado (quando disponível)
            pdf_url TEXT,                     -- link do DANFE/DANFSE em PDF
            criado_em TEXT,
            atualizado_em TEXT
        )""",
        # ---------------- Agendamentos ----------------
        f"""CREATE TABLE IF NOT EXISTS agendamentos (
            id {pk},
            cliente_id INTEGER REFERENCES clientes(id),
            veiculo_id INTEGER REFERENCES veiculos(id),
            mecanico_id INTEGER REFERENCES usuarios(id),
            servico_id INTEGER,               -- serviço previsto (opcional)
            data TEXT,                        -- data do agendamento (YYYY-MM-DD)
            hora TEXT,                        -- hora (HH:MM)
            descricao TEXT,                   -- serviço/observação em texto
            status TEXT DEFAULT 'agendado',   -- agendado, confirmado, compareceu, faltou, cancelado
            os_id INTEGER,                    -- OS gerada a partir do agendamento (quando houver)
            criado_em TEXT
        )""",
        # ---------------- Garantias (geradas ao finalizar OS com prazo) ----------------
        f"""CREATE TABLE IF NOT EXISTS garantias (
            id {pk},
            os_id INTEGER REFERENCES ordens_servico(id),
            cliente_id INTEGER REFERENCES clientes(id),
            veiculo_id INTEGER REFERENCES veiculos(id),
            descricao TEXT,                   -- texto da garantia (ex.: "3 meses")
            data_inicio TEXT,                 -- YYYY-MM-DD
            data_fim TEXT,                    -- YYYY-MM-DD
            dias_garantia INTEGER,
            status TEXT DEFAULT 'vigente',    -- vigente, vencida, acionada
            obs TEXT,
            criado_em TEXT
        )""",
        # ---------------- Conta corrente do cliente (saldo a favor) ----------------
        f"""CREATE TABLE IF NOT EXISTS clientes_conta (
            id {pk},
            cliente_id INTEGER NOT NULL REFERENCES clientes(id),
            tipo TEXT NOT NULL,               -- credito (aumenta o saldo) | debito (usa o saldo)
            valor REAL NOT NULL,              -- sempre positivo
            descricao TEXT,
            origem TEXT,                      -- manual, baixa, uso_financeiro, uso_caixa, estorno_caixa
            financeiro_id INTEGER,            -- lançamento do financeiro relacionado
            pagamento_id INTEGER,             -- pagamento do caixa relacionado
            usuario_id INTEGER,
            criado_em TEXT
        )""",
        # ---------------- Tentativas de login (bloqueio temporário) ----------------
        f"""CREATE TABLE IF NOT EXISTS login_tentativas (
            id {pk},
            chave TEXT NOT NULL,              -- 'u:<login>' ou 'ip:<endereço>'
            falhas INTEGER DEFAULT 0,
            primeira_falha TEXT,              -- início da janela de contagem
            bloqueado_ate TEXT                -- bloqueado até esta data/hora (NULL = livre)
        )""",
        # ---------------- Programa de fidelidade (pontos) ----------------
        f"""CREATE TABLE IF NOT EXISTS fidelidade_mov (
            id {pk},
            cliente_id INTEGER NOT NULL REFERENCES clientes(id),
            tipo TEXT NOT NULL,               -- ganho, estorno, resgate, ajuste
            pontos INTEGER NOT NULL,          -- positivo soma, negativo retira
            descricao TEXT,
            os_id INTEGER,                    -- OS/orçamento que gerou o ganho/estorno
            valor_base REAL,                  -- valor pago que gerou os pontos
            usuario_id INTEGER,
            criado_em TEXT
        )""",
        # ---------------- Conciliação bancária (extratos OFX) ----------------
        f"""CREATE TABLE IF NOT EXISTS conciliacao_extratos (
            id {pk},
            banco TEXT,                       -- BANKID/ORG do OFX
            conta TEXT,                       -- ACCTID do OFX
            arquivo TEXT,                     -- nome do arquivo importado
            inicio TEXT, fim TEXT,            -- período do extrato (YYYY-MM-DD)
            saldo_final REAL,                 -- LEDGERBAL do OFX
            usuario_id INTEGER,
            criado_em TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS conciliacao_transacoes (
            id {pk},
            extrato_id INTEGER REFERENCES conciliacao_extratos(id),
            conta TEXT,
            fitid TEXT,                       -- id da transação no banco (evita importar 2x)
            data TEXT,                        -- YYYY-MM-DD
            valor REAL,                       -- positivo = crédito, negativo = débito
            descricao TEXT,
            documento TEXT,
            status TEXT DEFAULT 'pendente',   -- pendente, conciliada, ignorada
            financeiro_id INTEGER,            -- lançamento conciliado
            conciliado_por INTEGER,
            conciliado_em TEXT,
            criado_em TEXT
        )""",
        # ---------------- Taxas de cartão (maquininha) ----------------
        f"""CREATE TABLE IF NOT EXISTS taxas_cartao (
            id {pk},
            bandeira TEXT,                    -- Visa, Master, Elo... ('Todas' = padrão)
            modalidade TEXT NOT NULL,         -- debito, credito
            parcelas INTEGER DEFAULT 1,       -- 1 = à vista
            percentual REAL DEFAULT 0,        -- taxa da maquininha (%)
            prazo_dias INTEGER DEFAULT 30,    -- dias até receber (informativo)
            ativo INTEGER DEFAULT 1,
            criado_em TEXT
        )""",
        # ---------------- Cheques (recebidos e emitidos) ----------------
        f"""CREATE TABLE IF NOT EXISTS cheques (
            id {pk},
            tipo TEXT NOT NULL,               -- 'recebido' ou 'emitido'
            numero TEXT,                      -- número do cheque
            banco TEXT,
            agencia TEXT,
            conta TEXT,
            titular TEXT,                     -- quem assinou (cliente ou a oficina)
            cliente_id INTEGER,               -- se recebido de um cliente
            fornecedor_id INTEGER,            -- se emitido para um fornecedor
            valor REAL DEFAULT 0,
            emissao TEXT,                     -- data de emissão (YYYY-MM-DD)
            bom_para TEXT,                    -- data pré-datado / vencimento
            status TEXT DEFAULT 'na_carteira',-- ver STATUS_CHEQUE
            os_id INTEGER,                    -- OS de origem (se houver)
            financeiro_id INTEGER,            -- lançamento gerado ao compensar
            observacao TEXT,
            criado_em TEXT,
            atualizado_em TEXT
        )""",
    ]

    conn = get_connection()
    try:
        cur = conn.cursor()
        for s in stmts:
            cur.execute(s)
        conn.commit()
        cur.close()
    finally:
        conn.close()

    _migrar_colunas()
    _migrar_numeracao_orcamentos()
    _seed_permissoes()
    _seed()


def _tem_coluna(tabela, coluna):
    """True se a coluna já existe na tabela (SQLite ou PostgreSQL)."""
    if DB_ENGINE == "postgres":
        cols = query(
            "SELECT column_name FROM information_schema.columns WHERE table_name=?",
            (tabela,))
        return coluna in {c["column_name"] for c in cols}
    return coluna in {c["name"] for c in query(f"PRAGMA table_info({tabela})")}


def _garantir_coluna(tabela, coluna, definicao):
    """
    Adiciona uma coluna a uma tabela existente, se ela ainda não existir.
    Necessário porque CREATE TABLE IF NOT EXISTS não altera tabelas já criadas
    (ex.: bancos que já estão no ar). Funciona em SQLite e PostgreSQL.
    """
    if DB_ENGINE == "postgres":
        cols = query(
            "SELECT column_name FROM information_schema.columns WHERE table_name=?",
            (tabela,))
        existentes = {c["column_name"] for c in cols}
    else:
        cols = query(f"PRAGMA table_info({tabela})")
        existentes = {c["name"] for c in cols}
    if coluna not in existentes:
        query(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {definicao}", commit=True)


def _migrar_colunas():
    """Migrações leves de schema aplicadas a cada boot (idempotentes)."""
    # Última atualização: vem primeiro, porque todo INSERT/UPDATE dessas
    # tabelas já grava a coluna (ver _carimbar_atualizacao). Registros antigos
    # começam com a data de criação.
    for tabela in TABELAS_COM_ATUALIZACAO:
        if not _tem_coluna(tabela, "atualizado_em"):
            _garantir_coluna(tabela, "atualizado_em", "TEXT")
            query(f"UPDATE {tabela} SET atualizado_em=criado_em WHERE atualizado_em IS NULL",
                  commit=True)
    _garantir_coluna("clientes", "numero", "TEXT")
    _garantir_coluna("clientes", "bairro", "TEXT")
    # Campos do orçamento (página dedicada)
    _garantir_coluna("ordens_servico", "validade", "TEXT")
    _garantir_coluna("ordens_servico", "forma_pagamento", "TEXT")
    _garantir_coluna("ordens_servico", "condicoes", "TEXT")
    _garantir_coluna("ordens_servico", "obs_finais", "TEXT")
    # Campos por item (código, unidade e desconto por linha)
    _garantir_coluna("os_itens", "codigo", "TEXT")
    _garantir_coluna("os_itens", "unidade", "TEXT")
    _garantir_coluna("os_itens", "desconto", "REAL DEFAULT 0")
    # Comissões: percentual por item vendido (0 = não comissiona)
    _garantir_coluna("servicos", "comissao_percentual", "REAL DEFAULT 0")
    _garantir_coluna("produtos", "comissao_percentual", "REAL DEFAULT 0")
    _garantir_coluna("os_itens", "comissao_percentual", "REAL DEFAULT 0")
    # Campos fiscais para NFS-e (serviços): código do serviço no município e
    # alíquota de ISS. Os produtos já têm NCM/CFOP/CEST para a NF-e.
    _garantir_coluna("servicos", "codigo_servico", "TEXT")     # item da lista municipal / LC 116
    _garantir_coluna("servicos", "iss_percentual", "REAL DEFAULT 0")
    # Boleto bancário (registrado via provedor): dados retornados pela API.
    _garantir_coluna("financeiro", "boleto_id", "TEXT")            # id da cobrança no provedor
    _garantir_coluna("financeiro", "boleto_status", "TEXT")        # pendente, registrado, pago, cancelado, erro
    _garantir_coluna("financeiro", "boleto_linha", "TEXT")         # linha digitável
    _garantir_coluna("financeiro", "boleto_codigo_barras", "TEXT")
    _garantir_coluna("financeiro", "boleto_url", "TEXT")           # link do PDF/fatura
    _garantir_coluna("financeiro", "boleto_nosso_numero", "TEXT")
    # Controle de vendas no cartão: dados da maquininha e valor líquido.
    _garantir_coluna("financeiro", "cartao_bandeira", "TEXT")
    _garantir_coluna("financeiro", "cartao_modalidade", "TEXT")     # debito, credito
    _garantir_coluna("financeiro", "cartao_parcelas", "INTEGER DEFAULT 1")
    _garantir_coluna("financeiro", "cartao_taxa", "REAL DEFAULT 0")       # % aplicada
    _garantir_coluna("financeiro", "cartao_valor_liquido", "REAL DEFAULT 0")
    _garantir_coluna("produtos", "etiqueta_impressa_em", "TEXT")  # data/hora da última impressão de etiqueta
    _garantir_coluna("produtos", "foto", "TEXT")  # base64 da foto do produto
    _garantir_coluna("clientes", "data_nascimento", "TEXT")
    _garantir_coluna("clientes", "sexo", "TEXT")   # F, M ou vazio (não informado)
    # OS de retorno por garantia
    _garantir_coluna("ordens_servico", "os_origem_id", "INTEGER")
    _garantir_coluna("ordens_servico", "garantia_id", "INTEGER")
    # Carnê / parcelamento
    _garantir_coluna("financeiro", "carne_id",        "TEXT")   # UUID do grupo de parcelas
    _garantir_coluna("financeiro", "num_parcela",     "INTEGER DEFAULT 1")
    _garantir_coluna("financeiro", "total_parcelas",  "INTEGER DEFAULT 1")
    # Limite de crédito por cliente (0 = sem limite definido)
    _garantir_coluna("clientes", "limite_credito", "REAL DEFAULT 0")
    # OS relacionadas ao orçamento (JSON array)
    _garantir_coluna("ordens_servico", "os_referencia", "TEXT")
    # Notificação de diagnóstico pendente para admin
    _garantir_coluna("ordens_servico", "diagnostico_notificado", "INTEGER DEFAULT 0")
    # Login por nome de usuário (ex.: "admin") em vez de e-mail
    _garantir_coluna("usuarios", "usuario", "TEXT")
    # Caixa integrado ao painel: forma e vínculo de cada movimentação
    _garantir_coluna("caixa_mov", "forma_pagamento", "TEXT")
    _garantir_coluna("caixa_mov", "pagamento_id", "INTEGER")
    _garantir_coluna("caixa_mov", "usuario_id", "INTEGER")
    # Situação financeira da OS/orçamento (o status operacional não muda)
    _garantir_coluna("ordens_servico", "status_pagamento", "TEXT")   # NULL/pendente, pago
    _garantir_coluna("ordens_servico", "pago_em", "TEXT")
    # Resumo do fechamento do caixa (auditoria)
    _garantir_coluna("caixa", "valor_esperado", "REAL")
    _garantir_coluna("caixa", "diferenca", "REAL")
    _garantir_coluna("caixa", "fechado_por", "INTEGER")
    # Notificações de diagnóstico / retirada da OS (antes ficavam em api/ordem_servico.py)
    _garantir_coluna("ordens_servico", "diagnostico_notificado", "INTEGER DEFAULT 0")
    _garantir_coluna("ordens_servico", "diagnostico_tecnico", "TEXT")
    _garantir_coluna("ordens_servico", "os_referencia", "TEXT")
    _garantir_coluna("ordens_servico", "orc_finalizado_notif", "INTEGER DEFAULT 0")
    _garantir_coluna("ordens_servico", "retirada_avisada_em", "TEXT")
    # KM do veículo na entrada da OS (alimenta o histórico do veículo)
    _garantir_coluna("ordens_servico", "quilometragem", "INTEGER")
    # Bancos em produção podem ter a tabela de garantias criada à mão: garante as colunas usadas
    _garantir_coluna("garantias", "dias_garantia", "INTEGER")
    _garantir_coluna("garantias", "obs", "TEXT")
    # Cadastro completo de fornecedores (usado em api/produtos.py; a tabela
    # original só tinha nome/cnpj/telefone/email e o cadastro falhava em banco novo)
    for _col in ("nome_fantasia", "ie", "telefone2", "contato", "site", "endereco",
                 "numero", "bairro", "cidade", "estado", "cep", "prazo_pagamento",
                 "observacoes", "whatsapp"):
        _garantir_coluna("fornecedores", _col, "TEXT")
    # Usadas pelo código mas nunca criadas (em banco novo o lançamento financeiro
    # e as variações de produto falhavam)
    _garantir_coluna("financeiro", "categoria", "TEXT")            # categoria da DRE
    _garantir_coluna("agendamentos", "lembrete_enviado", "TEXT")   # push "falta 1 hora" já enviado
    # Histórico de notas de compra: também guarda as notas lançadas sem XML
    for _col, _tipo in (("origem", "TEXT DEFAULT 'xml'"), ("numero", "TEXT"), ("serie", "TEXT"),
                        ("fornecedor_id", "INTEGER"), ("data_emissao", "TEXT"), ("frete", "REAL DEFAULT 0"),
                        ("outras", "REAL DEFAULT 0"), ("desconto", "REAL DEFAULT 0"), ("obs", "TEXT"),
                        ("usuario_id", "INTEGER"),
                        # Cálculo do imposto (quadro do DANFE / ICMSTot do XML)
                        ("valor_produtos", "REAL DEFAULT 0"), ("seguro", "REAL DEFAULT 0"),
                        ("base_icms", "REAL DEFAULT 0"), ("valor_icms", "REAL DEFAULT 0"),
                        ("base_icms_st", "REAL DEFAULT 0"), ("valor_icms_st", "REAL DEFAULT 0"),
                        ("valor_ipi", "REAL DEFAULT 0"),
                        # Nota de serviço recebida de terceiros (origem = 'servico')
                        ("os_id", "INTEGER"), ("codigo_verificacao", "TEXT"), ("descricao", "TEXT"),
                        ("aliquota_iss", "REAL DEFAULT 0"), ("valor_iss", "REAL DEFAULT 0"),
                        ("iss_retido", "INTEGER DEFAULT 0"), ("ret_ir", "REAL DEFAULT 0"),
                        ("ret_inss", "REAL DEFAULT 0"), ("ret_pis", "REAL DEFAULT 0"),
                        ("ret_cofins", "REAL DEFAULT 0"), ("ret_csll", "REAL DEFAULT 0"),
                        ("valor_liquido", "REAL DEFAULT 0")):
        _garantir_coluna("xml_importacoes", _col, _tipo)
    _garantir_coluna("produtos", "produto_pai_id", "INTEGER")      # variação -> produto pai
    _garantir_coluna("produtos", "variacao_atributo", "TEXT")      # ex.: "Cor: Preto"
    # PDF (DANFE/DANFCE/DANFSE) devolvido pelo provedor fiscal, em base64
    _garantir_coluna("notas_fiscais", "pdf_base64", "TEXT")
    # Ano em que o cliente recebeu o email de parabéns (evita envio duplicado)
    _garantir_coluna("clientes", "parabens_enviado_ano", "INTEGER")
    # Comissão: data em que foi liberada (NULL = aguardando o pagamento da OS).
    # Na criação da coluna, as comissões que já existiam contam como liberadas.
    if not _tem_coluna("comissoes", "liberada_em"):
        _garantir_coluna("comissoes", "liberada_em", "TEXT")
        query("UPDATE comissoes SET liberada_em=criado_em WHERE liberada_em IS NULL", commit=True)
    # Campos fiscais do serviço (antes ficavam em api/servicos.py)
    _garantir_coluna("servicos", "codigo_servico", "TEXT")
    _garantir_coluna("servicos", "iss_percentual", "REAL")
    _preencher_usuario_login()


def _preencher_usuario_login():
    """
    Preenche a coluna 'usuario' dos usuários antigos com a parte do e-mail
    antes do '@' (admin@oficina.com -> admin). Se o nome já estiver em uso,
    acrescenta o id (ex.: joao2). Idempotente: só mexe em quem está vazio.
    """
    pendentes = query(
        "SELECT id, email FROM usuarios WHERE usuario IS NULL OR usuario='' ORDER BY id")
    for u in pendentes:
        base = (u["email"] or "").split("@")[0].strip().lower() or f"usuario{u['id']}"
        login = base
        if query("SELECT id FROM usuarios WHERE usuario=? AND id<>?",
                 (login, u["id"]), fetchone=True):
            login = f"{base}{u['id']}"
        query("UPDATE usuarios SET usuario=? WHERE id=?", (login, u["id"]), commit=True)
    # Garante que dois usuários não tenham o mesmo login
    query("CREATE UNIQUE INDEX IF NOT EXISTS idx_usuarios_usuario ON usuarios(usuario)",
          commit=True)


def buscar_usuario_login(login):
    """
    Busca um usuário pelo nome de login OU pelo e-mail (sem diferenciar
    maiúsculas/minúsculas). Use esta função na rota de login.
    """
    login = (login or "").strip().lower()
    if not login:
        return None
    return query(
        "SELECT * FROM usuarios WHERE LOWER(usuario)=? OR LOWER(email)=?",
        (login, login), fetchone=True)


# Módulos controláveis por permissão e o nível padrão de cada perfil.
# Níveis: 0 = sem acesso, 1 = visualizar, 2 = completo (criar/editar/excluir).
MODULOS_PERMISSAO = [
    "dashboard", "clientes", "veiculos", "ordem_servico", "orcamentos",
    "servicos", "produtos", "fornecedores", "estoque", "xml",
    "financeiro", "cobrancas", "mala_direta", "pdv", "caixa",
    "relatorios", "notas_fiscais", "agendamentos", "lembretes", "nps",
    "cartao", "cheques", "usuarios", "logs",
    "suporte",   # OS de Suporte ao Sistema (DevSystem): padrão só o administrador
]

_PERMISSOES_PADRAO = {
    "gerente":    {"dashboard":2,"clientes":2,"veiculos":2,"ordem_servico":2,"orcamentos":2,"servicos":2,"produtos":2,"fornecedores":2,"estoque":2,"xml":2,"financeiro":2,"cobrancas":2,"mala_direta":2,"pdv":2,"caixa":2,"relatorios":2,"notas_fiscais":2,"agendamentos":2,"lembretes":2,"nps":2,"cartao":2,"cheques":2,"usuarios":1,"logs":1},
    "atendente":  {"dashboard":1,"clientes":2,"veiculos":2,"ordem_servico":2,"orcamentos":2,"servicos":1,"produtos":1,"fornecedores":0,"estoque":1,"xml":0,"financeiro":1,"cobrancas":1,"mala_direta":0,"pdv":2,"caixa":0,"relatorios":1,"notas_fiscais":0,"agendamentos":2,"lembretes":2,"nps":0,"cartao":0,"cheques":0,"usuarios":0,"logs":0},
    "mecanico":   {"dashboard":0,"clientes":1,"veiculos":1,"ordem_servico":2,"orcamentos":0,"servicos":0,"produtos":1,"fornecedores":0,"estoque":0,"xml":0,"financeiro":0,"cobrancas":0,"mala_direta":0,"pdv":0,"caixa":0,"relatorios":0,"notas_fiscais":0,"agendamentos":1,"lembretes":0,"nps":0,"cartao":0,"cheques":0,"usuarios":0,"logs":0},
    "financeiro": {"dashboard":1,"clientes":1,"veiculos":0,"ordem_servico":1,"orcamentos":1,"servicos":0,"produtos":0,"fornecedores":1,"estoque":0,"xml":0,"financeiro":2,"cobrancas":2,"mala_direta":2,"pdv":2,"caixa":2,"relatorios":1,"notas_fiscais":2,"agendamentos":1,"lembretes":1,"nps":1,"cartao":2,"cheques":2,"usuarios":0,"logs":0},
    "caixa":      {"dashboard":1,"clientes":1,"veiculos":0,"ordem_servico":1,"orcamentos":0,"servicos":0,"produtos":0,"fornecedores":0,"estoque":0,"xml":0,"financeiro":1,"cobrancas":0,"mala_direta":0,"pdv":2,"caixa":2,"relatorios":0,"notas_fiscais":0,"agendamentos":1,"lembretes":0,"nps":0,"cartao":1,"cheques":1,"usuarios":0,"logs":0},
}


def _migrar_numeracao_orcamentos():
    """
    Renumera orçamentos que ainda têm prefixo OS- (criados antes da separação
    de numeração). Idempotente: só toca registros com eh_orcamento=1 e numero
    começando com 'OS-'. Roda uma vez no primeiro boot após o deploy.
    """
    like_os = "OS-%"
    like_orc = "ORC-%"
    orcamentos = query(
        "SELECT id, numero FROM ordens_servico "
        "WHERE eh_orcamento=1 AND numero LIKE ?  ORDER BY id ASC",
        (like_os,)
    )
    if not orcamentos:
        return
    # Conta quantos ORC- já existem para continuar a sequência
    r = query(
        "SELECT COUNT(*) AS n FROM ordens_servico "
        "WHERE eh_orcamento=1 AND numero LIKE ?",
        (like_orc,),
        fetchone=True
    )
    proximo = (r["n"] if r else 0) + 1
    for orc in orcamentos:
        novo_numero = f"ORC-{proximo:06d}"
        query(
            "UPDATE ordens_servico SET numero=? WHERE id=?",
            (novo_numero, orc["id"]), commit=True
        )
        proximo += 1


def _seed_permissoes():
    """Cria as permissões padrão se a tabela ainda estiver vazia."""
    existe = query("SELECT COUNT(*) AS n FROM permissoes", fetchone=True)
    if existe and existe["n"]:
        _migrar_permissoes()   # tabela já existe: garante módulos novos
        return
    for perfil, mods in _PERMISSOES_PADRAO.items():
        for modulo, nivel in mods.items():
            query("INSERT INTO permissoes (perfil, modulo, nivel) VALUES (?,?,?)",
                  (perfil, modulo, nivel), commit=True)


def _migrar_permissoes():
    """
    Garante que módulos de permissão adicionados depois existam para cada perfil.
    Ex.: 'orcamentos' foi separado de 'ordem_servico' — bancos antigos não o têm.
    Padrão: mesmo nível da OS, mas o mecânico nunca faz orçamento (0).
    """
    for perfil in ["gerente", "atendente", "mecanico", "financeiro", "caixa"]:
        for modulo in MODULOS_PERMISSAO:
            existe = query("SELECT id FROM permissoes WHERE perfil=? AND modulo=?",
                           (perfil, modulo), fetchone=True)
            if existe:
                continue
            if modulo == "orcamentos":
                os_row = query("SELECT nivel FROM permissoes WHERE perfil=? AND modulo='ordem_servico'",
                               (perfil,), fetchone=True)
                nivel = 0 if perfil == "mecanico" else (os_row["nivel"] if os_row else 0)
            else:
                nivel = _PERMISSOES_PADRAO.get(perfil, {}).get(modulo, 0)
            query("INSERT INTO permissoes (perfil, modulo, nivel) VALUES (?,?,?)",
                  (perfil, modulo, nivel), commit=True)


def _seed():
    """Insere um usuário administrador padrão se a tabela estiver vazia."""
    from werkzeug.security import generate_password_hash

    existe = query("SELECT COUNT(*) AS n FROM usuarios", fetchone=True)
    if existe and existe["n"] == 0:
        query(
            "INSERT INTO usuarios (nome, usuario, email, senha_hash, perfil, ativo, criado_em) "
            "VALUES (?,?,?,?,?,?,?)",
            ("Administrador", "admin", "admin@oficina.com",
             generate_password_hash("admin123"), "administrador", 1, now()),
            commit=True,
        )
        print(">> Usuário admin criado: admin / admin123")


def registrar_log(usuario_id, acao, detalhe=""):
    """Grava um log de operação importante."""
    query(
        "INSERT INTO logs (usuario_id, acao, detalhe, criado_em) VALUES (?,?,?,?)",
        (usuario_id, acao, detalhe, now()),
        commit=True,
    )
