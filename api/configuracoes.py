"""
configuracoes.py — Configurações gerais da empresa (nome, CNPJ, telefone, logo).

Guardadas como pares chave/valor na tabela 'configuracoes'. A logo é
armazenada como Data URL (base64) para persistir no banco — importante em
hospedagens com disco efêmero (ex.: Railway), onde arquivos em pasta somem
a cada deploy.

Leitura: liberada a qualquer usuário logado (usada no recibo e no menu).
Escrita: somente administrador.
"""

from flask import Blueprint, request, jsonify, session
from database.database import query, registrar_log
from api.usuarios import login_obrigatorio, perfil_permitido

configuracoes_bp = Blueprint("configuracoes", __name__)

CHAVES = ["empresa_nome", "empresa_cnpj", "empresa_telefone", "empresa_cep",
          "empresa_endereco", "empresa_numero", "empresa_bairro", "empresa_cidade",
          "empresa_estado", "empresa_logo",
          "empresa_regime_tributario", "empresa_inscricao_estadual",
          "empresa_inscricao_municipal", "nfe_ambiente",
          "modo_financeiro", "modulo_nfe",
          # Notas de serviço recebidas de terceiros (retífica, guincho...): "1" liga
          "servicos_terceiros_ativo",
          # Preço de compra na entrada de nota: "real" (rateia frete/IPI/ST) ou "nota"
          "custo_entrada",
          # Suporte DevSystem: endereço do SysAdmin e chave de integração do cliente
          "suporte_url", "suporte_token",
          # NFC-e (cupom fiscal das peças) — certificado e CSC ficam na BrasilNFe
          "nfce_serie", "nfce_ativo", "nfce_ambiente",
          # Provedor fiscal (BrasilNFe faz assinatura/transmissão de NFC-e, NF-e e NFS-e)
          "fiscal_provedor", "brasilnfe_token", "fiscal_csosn_padrao", "fiscal_pis_cofins_cst",
          "fiscal_origem_padrao", "fiscal_cfop_padrao",
          # NFS-e (nota de serviço municipal)
          "nfse_ativo", "nfse_ambiente",
          "nfse_codigo_municipio", "nfse_codigo_tributacao", "nfse_iss_retido",
          "nfse_info_pecas",   # "1" = lista as peças na descrição da NFS-e (só informativo)
          "boleto_provedor", "boleto_ambiente", "boleto_token", "boleto_metodo",
          "boleto_banco", "boleto_agencia", "boleto_conta", "boleto_convenio",
          "boleto_carteira", "boleto_banco_ambiente", "boleto_banco_credenciais",
          # SMTP para envio de emails (cotações, pedidos)
          "smtp_host", "smtp_porta", "smtp_usuario", "smtp_senha",
          "smtp_ssl", "smtp_email_remetente", "smtp_nome_remetente",
          # Email automático de parabéns aos clientes ("0" desativa; padrão ativado)
          "parabens_auto",
          # Quando liberar a comissão do mecânico: "finalizacao" (padrão) ou "recebimento"
          "comissao_momento",
          # Cópia do backup diário por e-mail (fora do servidor)
          "backup_email_ativo", "backup_email_destino",
          # Programa de fidelidade (pontos -> saldo a favor do cliente)
          "fidelidade_ativo", "fidelidade_reais_por_ponto", "fidelidade_valor_ponto",
          "fidelidade_minimo_resgate",
          # Impressora de etiquetas
          "etiqueta_tipo", "etiqueta_mostrar_preco", "etiqueta_mostrar_barras",
          "etiqueta_mostrar_local", "etiqueta_mostrar_empresa"]

# Segredos: nunca saem do servidor. O GET devolve só a MASCARA quando há valor
# (a tela sabe que está "configurado") e o POST ignora a máscara (mantém o atual).
SEGREDOS = {"smtp_senha", "nfe_token", "nfse_token", "boleto_token",
            "boleto_banco_credenciais", "nfe_certificado_pfx", "nfce_certificado_pfx",
            "nfe_certificado_senha", "nfce_csc", "brasilnfe_token",
            "push_vapid_privada", "suporte_token"}
MASCARA = "••••••••"

# Limite da logo em base64 (~400 KB de imagem) para não inchar o banco/respostas.
LIMITE_LOGO = 600_000


def obter_config():
    """Retorna um dict {chave: valor} com as configurações salvas."""
    linhas = query("SELECT chave, valor FROM configuracoes")
    return {l["chave"]: l["valor"] for l in linhas}


@configuracoes_bp.route("/api/marca", methods=["GET"])
def marca():
    """
    Marca da empresa (nome + logo) para exibir na tela de login — leitura
    PÚBLICA (sem login), pois aparece antes de o usuário entrar. Só expõe
    nome e logo; dados sensíveis (CNPJ, endereço) continuam protegidos.
    """
    c = obter_config()
    return jsonify({"empresa_nome": c.get("empresa_nome"), "empresa_logo": c.get("empresa_logo")})


@configuracoes_bp.route("/api/configuracoes", methods=["GET"])
@login_obrigatorio
def obter():
    """Configurações para as telas — segredos mascarados para qualquer perfil."""
    c = obter_config()
    for chave in SEGREDOS:
        if c.get(chave):
            c[chave] = MASCARA
    return jsonify(c)


@configuracoes_bp.route("/api/configuracoes", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador")
def salvar():
    d = request.get_json(force=True)
    logo = d.get("empresa_logo")
    if logo and len(logo) > LIMITE_LOGO:
        return jsonify({"erro": "Logo muito grande. Use uma imagem menor (até ~400 KB)."}), 400

    for chave in CHAVES:
        if chave not in d:
            continue
        valor = d.get(chave)
        # Campo secreto que voltou com a máscara (ou com parte dela) = não foi alterado
        if chave in SEGREDOS and isinstance(valor, str) and MASCARA[:4] in valor:
            continue
        existe = query("SELECT id FROM configuracoes WHERE chave=?", (chave,), fetchone=True)
        if existe:
            query("UPDATE configuracoes SET valor=? WHERE id=?", (valor, existe["id"]), commit=True)
        else:
            query("INSERT INTO configuracoes (chave, valor) VALUES (?,?)", (chave, valor), commit=True)

    if "suporte_url" in d or "suporte_token" in d:
        from api.suporte import verificar_logo
        verificar_logo()
    registrar_log(session["user_id"], "salvar_configuracoes", "Configurações da empresa atualizadas")
    return jsonify({"ok": True})


# =========================================================================
# BACKUP DO BANCO DE DADOS (via psycopg2 — sem pg_dump)
# =========================================================================
import os, threading, time
from pathlib import Path
from datetime import datetime

# Pasta "backups" na raiz do projeto (no Railway a raiz é /app → /app/backups).
# Pode ser sobrescrita pela variável de ambiente BACKUP_DIR.
BACKUP_DIR = Path(os.getenv("BACKUP_DIR") or Path(__file__).resolve().parent.parent / "backups")
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_RETENCAO = 7


def _split_sql(sql):
    """Divide SQL em statements sem depender do sqlparse."""
    statements, current, in_string, string_char = [], [], False, None
    for char in sql:
        if in_string:
            current.append(char)
            if char == string_char: in_string = False
        elif char in ("'", '"'):
            in_string, string_char = True, char
            current.append(char)
        elif char == ';':
            current.append(char)
            stmt = ''.join(current).strip()
            if stmt and not stmt.startswith('--'): statements.append(stmt)
            current = []
        else:
            current.append(char)
    stmt = ''.join(current).strip()
    if stmt and not stmt.startswith('--'): statements.append(stmt)
    return statements


def _gerar_backup():
    """
    Gera backup do PostgreSQL usando psycopg2 puro (sem pg_dump).
    Exporta todas as tabelas como INSERT INTO statements.
    """
    import urllib.parse as _up

    db_url = os.getenv("DATABASE_URL", "")
    if not db_url:
        return None, "DATABASE_URL não configurada"

    try:
        import psycopg2
    except ImportError:
        return None, "psycopg2 não instalado"

    agora = datetime.now().strftime("%Y%m%d_%H%M%S")
    arquivo = BACKUP_DIR / f"backup_{agora}.sql"

    try:
        p = _up.urlparse(db_url.replace("postgres://", "postgresql://"))
        conn = psycopg2.connect(
            host=p.hostname, port=p.port or 5432,
            user=p.username, password=p.password,
            dbname=p.path.lstrip("/"), connect_timeout=30,
        )
        cur = conn.cursor()

        with open(arquivo, "w", encoding="utf-8") as f:
            f.write(f"-- Backup DevSystem PRIME\n")
            f.write(f"-- Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n\n")
            f.write("SET client_encoding = 'UTF8';\n")
            f.write("SET standard_conforming_strings = on;\n\n")

            cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
            tabelas = [r[0] for r in cur.fetchall()]

            for tabela in tabelas:
                cur.execute(f'SELECT COUNT(*) FROM "{tabela}"')
                if cur.fetchone()[0] == 0:
                    continue
                cur.execute(f'SELECT * FROM "{tabela}"')
                cols = [desc[0] for desc in cur.description]
                cols_str = ", ".join(f'"{c}"' for c in cols)
                f.write(f'\n-- {tabela}\nDELETE FROM "{tabela}";\n')
                batch = cur.fetchmany(500)
                while batch:
                    for row in batch:
                        vals = []
                        for v in row:
                            if v is None: vals.append("NULL")
                            elif isinstance(v, bool): vals.append("TRUE" if v else "FALSE")
                            elif isinstance(v, (int, float)): vals.append(str(v))
                            else: vals.append("'" + str(v).replace("'", "''") + "'")
                        f.write(f'INSERT INTO "{tabela}" ({cols_str}) VALUES ({", ".join(vals)});\n')
                    batch = cur.fetchmany(500)

            # Reseta sequências
            cur.execute("SELECT sequence_name FROM information_schema.sequences WHERE sequence_schema='public'")
            f.write("\n-- Sequências\n")
            for (seq,) in cur.fetchall():
                cur.execute(f'SELECT last_value FROM "{seq}"')
                lv = cur.fetchone()[0]
                f.write(f"SELECT setval('{seq}', {lv}, true);\n")

        cur.close(); conn.close()
        # Remove backups antigos
        backups = sorted(BACKUP_DIR.glob("backup_*.sql"), key=lambda f: f.stat().st_mtime)
        for antigo in backups[:-BACKUP_RETENCAO]:
            antigo.unlink(missing_ok=True)
        return str(arquivo), None

    except Exception as e:
        if arquivo.exists(): arquivo.unlink(missing_ok=True)
        return None, str(e)


# -------------------------------------------------------------------------
# Cópia do backup FORA do servidor (por e-mail)
# -------------------------------------------------------------------------
# O disco do Railway é apagado a cada deploy: o backup só está seguro quando
# sai do servidor. Cada backup diário vai compactado (.sql.gz) para o e-mail
# configurado, usando o SMTP das Configurações.
LIMITE_ANEXO = 20 * 1024 * 1024   # maioria dos provedores aceita até ~20-25 MB


def _gravar_status(chave, valor):
    """Guarda um status interno (último backup, último envio) em configuracoes."""
    if query("SELECT id FROM configuracoes WHERE chave=?", (chave,), fetchone=True):
        query("UPDATE configuracoes SET valor=? WHERE chave=?", (valor, chave), commit=True)
    else:
        query("INSERT INTO configuracoes (chave, valor) VALUES (?,?)", (chave, valor), commit=True)


def _tamanho_legivel(n):
    return f"{n/1024/1024:.2f} MB" if n > 1024 * 1024 else f"{n/1024:.1f} KB"


def _enviar_backup_email(caminho, forcar=False):
    """
    Envia o arquivo de backup compactado por e-mail. Retorna (ok, mensagem).
    Sem e-mail configurado (ou envio desativado) não faz nada, a menos que forcar=True.
    """
    import gzip
    from email.mime.application import MIMEApplication
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from api.clientes import _smtp_cfg, _abrir_smtp

    cfg = obter_config()
    destinos = [e.strip() for e in (cfg.get("backup_email_destino") or "").replace(";", ",").split(",")
                if "@" in e]
    if not forcar and str(cfg.get("backup_email_ativo") or "0") != "1":
        return False, "envio por e-mail desativado"
    if not destinos:
        return False, "informe o e-mail que recebe os backups"
    smtp = _smtp_cfg(cfg)
    if not smtp:
        return False, "configure o SMTP (seção Email) para enviar o backup"

    bruto = Path(caminho).read_bytes()
    compactado = gzip.compress(bruto)
    nome = Path(caminho).name + ".gz"
    empresa = cfg.get("empresa_nome") or "Oficina"
    data = datetime.now().strftime("%d/%m/%Y %H:%M")
    grande = len(compactado) > LIMITE_ANEXO

    msg = MIMEMultipart()
    msg["Subject"] = f"Backup do sistema — {empresa} — {data} ({_tamanho_legivel(len(compactado))})"
    msg["From"] = f"{smtp['nome_remetente']} <{smtp['remetente']}>"
    msg["To"] = ", ".join(destinos)
    if grande:
        texto = (f"O backup de {data} ficou com {_tamanho_legivel(len(compactado))} compactado, acima do "
                 f"limite de anexo do e-mail. Ele foi gerado no servidor ({Path(caminho).name}): baixe-o em "
                 f"Configurações → Backup do Banco de Dados e guarde em local seguro.")
    else:
        texto = (f"Backup automático do banco de dados de {empresa}, gerado em {data}.\n\n"
                 f"Arquivo: {nome} ({_tamanho_legivel(len(compactado))}, original {_tamanho_legivel(len(bruto))}).\n"
                 f"Guarde este e-mail. Para restaurar: Configurações → Backup do Banco de Dados → "
                 f"Restaurar de arquivo, e escolha o .sql.gz (não precisa descompactar).")
    msg.attach(MIMEText(texto, "plain", "utf-8"))
    if not grande:
        anexo = MIMEApplication(compactado, Name=nome)
        anexo["Content-Disposition"] = f'attachment; filename="{nome}"'
        msg.attach(anexo)
    try:
        srv = _abrir_smtp(smtp)
        srv.sendmail(smtp["remetente"], destinos, msg.as_string())
        srv.quit()
    except Exception as e:
        return False, f"falha ao enviar e-mail: {e}"
    if grande:
        return False, f"backup grande demais para anexo ({_tamanho_legivel(len(compactado))}): aviso enviado"
    return True, f"enviado para {', '.join(destinos)} ({_tamanho_legivel(len(compactado))})"


def _rotina_backup(origem="automatico", enviar=True, forcar_envio=False):
    """Gera o backup, envia por e-mail e grava o resultado para a tela mostrar."""
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    caminho, erro = _gerar_backup()
    if not caminho:
        _gravar_status("backup_ultimo_resultado", f"{agora} — ERRO ({origem}): {erro}")
        print(f"[BACKUP] Erro: {erro}")
        return None, erro, None
    tam = _tamanho_legivel(Path(caminho).stat().st_size)
    _gravar_status("backup_ultimo_resultado", f"{agora} — ok ({origem}): {Path(caminho).name}, {tam}")
    envio = None
    if enviar:
        ok, envio = _enviar_backup_email(caminho, forcar=forcar_envio)
        if ok or forcar_envio or "desativado" not in envio:
            _gravar_status("backup_envio_resultado", f"{agora} — {'ok' if ok else 'NÃO ENVIADO'}: {envio}")
    print(f"[BACKUP] OK: {caminho}" + (f" | e-mail: {envio}" if envio else ""))
    return caminho, None, envio


def _agendar_backup_diario():
    """Todo dia às 23h no horário de Brasília (o servidor do Railway roda em UTC)."""
    from datetime import timedelta, timezone
    fuso_br = timezone(timedelta(hours=-3))

    def _loop():
        while True:
            agora = datetime.now(fuso_br)
            alvo = agora.replace(hour=23, minute=0, second=0, microsecond=0)
            if agora >= alvo:
                alvo += timedelta(days=1)
            time.sleep((alvo - agora).total_seconds())
            try:
                _rotina_backup("automático")
            except Exception as e:
                print(f"[BACKUP] Erro inesperado: {e}")
    threading.Thread(target=_loop, daemon=True, name="backup-diario").start()

_agendar_backup_diario()


@configuracoes_bp.route("/api/backup/gerar", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador")
def gerar_backup_manual():
    caminho, erro, _ = _rotina_backup("manual", enviar=False)
    if erro:
        return jsonify({"erro": erro}), 500
    tamanho = Path(caminho).stat().st_size
    return jsonify({
        "ok": True,
        "arquivo": Path(caminho).name,
        "tamanho": f"{tamanho/1024/1024:.2f} MB" if tamanho > 1024*1024 else f"{tamanho/1024:.1f} KB",
    })


@configuracoes_bp.route("/api/backup/enviar-email", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador")
def enviar_backup_email_agora():
    """Gera um backup e envia por e-mail agora (para testar a configuração)."""
    caminho, erro, envio = _rotina_backup("manual", enviar=True, forcar_envio=True)
    if erro:
        return jsonify({"erro": f"Backup não gerado: {erro}"}), 500
    ok = envio and envio.startswith("enviado")
    registrar_log(session["user_id"], "backup_email", envio or "")
    return jsonify({"ok": bool(ok), "mensagem": envio}), (200 if ok else 400)


@configuracoes_bp.route("/api/backup/status", methods=["GET"])
@login_obrigatorio
@perfil_permitido("administrador")
def status_backup():
    c = obter_config()
    return jsonify({"ultimo_backup": c.get("backup_ultimo_resultado"),
                    "ultimo_envio": c.get("backup_envio_resultado")})


@configuracoes_bp.route("/api/backup/listar", methods=["GET"])
@login_obrigatorio
@perfil_permitido("administrador")
def listar_backups():
    backups = sorted(BACKUP_DIR.glob("backup_*.sql"), key=lambda f: f.stat().st_mtime, reverse=True)
    return jsonify({"backups": [{
        "arquivo": f.name,
        "tamanho": f"{f.stat().st_size/1024/1024:.2f} MB" if f.stat().st_size > 1024*1024 else f"{f.stat().st_size/1024:.1f} KB",
        "criado_em": datetime.fromtimestamp(f.stat().st_mtime).strftime("%d/%m/%Y %H:%M"),
    } for f in backups], "total": len(backups)})


@configuracoes_bp.route("/api/backup/baixar/<nome>", methods=["GET"])
@login_obrigatorio
@perfil_permitido("administrador")
def baixar_backup(nome):
    from flask import send_file
    import re
    if not re.match(r"^backup_\d{8}_\d{6}\.sql$", nome):
        return jsonify({"erro": "Arquivo inválido"}), 400
    caminho = BACKUP_DIR / nome
    if not caminho.exists():
        return jsonify({"erro": "Arquivo não encontrado"}), 404
    return send_file(str(caminho), as_attachment=True, download_name=nome,
                     mimetype="application/octet-stream")


@configuracoes_bp.route("/api/backup/restaurar/<nome>", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador")
def restaurar_backup(nome):
    """
    Restaura o banco a partir de um arquivo de backup.
    ATENÇÃO: apaga os dados atuais e reinsere os do backup.
    Antes de restaurar, gera automaticamente um backup dos dados atuais.
    """
    import re, urllib.parse as _up

    # Valida nome do arquivo
    if not re.match(r"^backup_\d{8}_\d{6}\.sql$", nome):
        return jsonify({"erro": "Arquivo inválido"}), 400

    caminho = BACKUP_DIR / nome
    if not caminho.exists():
        return jsonify({"erro": "Arquivo de backup não encontrado"}), 404

    db_url = os.getenv("DATABASE_URL", "")
    if not db_url:
        return jsonify({"erro": "DATABASE_URL não configurada"}), 500

    try:
        import psycopg2
    except ImportError:
        return jsonify({"erro": "psycopg2 não instalado"}), 500

    # 1) Gera backup de segurança dos dados atuais ANTES de restaurar
    backup_seguranca, erro_seg = _gerar_backup()
    if not backup_seguranca:
        return jsonify({"erro": f"Falha ao gerar backup de segurança antes de restaurar: {erro_seg}"}), 500

    # 2) Lê o arquivo SQL
    try:
        sql_content = caminho.read_text(encoding="utf-8")
    except Exception as e:
        return jsonify({"erro": f"Erro ao ler arquivo de backup: {e}"}), 500

    # 3) Executa o SQL no banco
    try:
        p = _up.urlparse(db_url.replace("postgres://", "postgresql://"))
        conn = psycopg2.connect(
            host=p.hostname, port=p.port or 5432,
            user=p.username, password=p.password,
            dbname=p.path.lstrip("/"), connect_timeout=30,
        )
        from api.suporte import ler_protegidas, repor_protegidas
        protegidas = ler_protegidas()
        conn.autocommit = False
        cur = conn.cursor()

        # Desativa constraints temporariamente para restaurar sem erro de FK
        cur.execute("SET session_replication_role = 'replica';")

        # Executa cada statement do SQL
        executados = 0
        for stmt in _split_sql(sql_content):
            stmt = stmt.strip()
            if not stmt or stmt.startswith("--"): continue
            try:
                cur.execute("SAVEPOINT sp;")
                cur.execute(stmt)
                cur.execute("RELEASE SAVEPOINT sp;")
                executados += 1
            except Exception:
                cur.execute("ROLLBACK TO SAVEPOINT sp;")

        # Reativa constraints
        cur.execute("SET session_replication_role = 'origin';")
        conn.commit()
        cur.close(); conn.close()
        repor_protegidas(protegidas)

        registrar_log(session["user_id"], "restaurar_backup",
                      f"arquivo={nome} backup_seguranca={Path(backup_seguranca).name}")
        return jsonify({
            "ok": True,
            "arquivo_restaurado": nome,
            "backup_seguranca": Path(backup_seguranca).name,
            "statements_executados": executados,
        })

    except Exception as e:
        return jsonify({
            "erro": f"Falha na restauração: {e}",
            "backup_seguranca": Path(backup_seguranca).name if backup_seguranca else None,
        }), 500


@configuracoes_bp.route("/api/backup/restaurar-upload", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador")
def restaurar_backup_upload():
    """
    Restaura o banco a partir de um arquivo .sql enviado pelo usuário
    (upload da máquina local). Igual ao restaurar_backup, mas recebe
    o arquivo via multipart/form-data em vez de buscar no servidor.
    """
    import re, urllib.parse as _up

    if "arquivo" not in request.files:
        return jsonify({"erro": "Nenhum arquivo enviado"}), 400

    arq = request.files["arquivo"]
    nome_arq = (arq.filename or "").lower()
    if not (nome_arq.endswith(".sql") or nome_arq.endswith(".sql.gz")):
        return jsonify({"erro": "Envie o arquivo .sql ou .sql.gz do backup"}), 400

    db_url = os.getenv("DATABASE_URL", "")
    if not db_url:
        return jsonify({"erro": "DATABASE_URL não configurada"}), 500

    try:
        import psycopg2
    except ImportError:
        return jsonify({"erro": "psycopg2 não instalado"}), 500

    # 1) Salva o arquivo enviado temporariamente
    from datetime import datetime as _dt
    agora = _dt.now().strftime("%Y%m%d_%H%M%S")
    tmp = BACKUP_DIR / f"upload_{agora}.sql"
    if nome_arq.endswith(".gz"):
        # Backup recebido por e-mail (.sql.gz): descompacta antes de restaurar
        import gzip
        try:
            tmp.write_bytes(gzip.decompress(arq.read()))
        except (OSError, EOFError) as e:
            return jsonify({"erro": f"Arquivo .gz inválido: {e}"}), 400
    else:
        arq.save(str(tmp))

    # 2) Gera backup de segurança antes de restaurar
    backup_seguranca, erro_seg = _gerar_backup()
    if not backup_seguranca:
        tmp.unlink(missing_ok=True)
        return jsonify({"erro": f"Falha ao gerar backup de segurança: {erro_seg}"}), 500

    # 3) Lê e executa o SQL
    try:
        sql_content = tmp.read_text(encoding="utf-8")
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return jsonify({"erro": f"Erro ao ler arquivo: {e}"}), 500

    try:
        p = _up.urlparse(db_url.replace("postgres://", "postgresql://"))
        conn = psycopg2.connect(
            host=p.hostname, port=p.port or 5432,
            user=p.username, password=p.password,
            dbname=p.path.lstrip("/"), connect_timeout=30,
        )
        from api.suporte import ler_protegidas, repor_protegidas
        protegidas = ler_protegidas()
        conn.autocommit = False
        cur = conn.cursor()
        cur.execute("SET session_replication_role = 'replica';")

        executados = 0
        for stmt in _split_sql(sql_content):
            stmt = stmt.strip()
            if not stmt or stmt.startswith("--"): continue
            try:
                cur.execute("SAVEPOINT sp;")
                cur.execute(stmt)
                cur.execute("RELEASE SAVEPOINT sp;")
                executados += 1
            except Exception:
                cur.execute("ROLLBACK TO SAVEPOINT sp;")

        cur.execute("SET session_replication_role = 'origin';")
        conn.commit()
        cur.close(); conn.close()
        repor_protegidas(protegidas)
        tmp.unlink(missing_ok=True)

        registrar_log(session["user_id"], "restaurar_backup_upload",
                      f"arquivo={arq.filename} backup_seguranca={Path(backup_seguranca).name}")
        return jsonify({
            "ok": True,
            "arquivo_restaurado": arq.filename,
            "backup_seguranca": Path(backup_seguranca).name,
            "statements_executados": executados,
        })
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return jsonify({
            "erro": f"Falha na restauração: {e}",
            "backup_seguranca": Path(backup_seguranca).name if backup_seguranca else None,
        }), 500
