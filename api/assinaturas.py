"""
assinaturas.py — Assinatura digital do cliente na Ordem de Serviço.

Duas formas de colher:
    - No balcão: o cliente assina com o dedo na tela (tablet/celular/PC).
    - Por link: o sistema gera um link único (/assinar/<token>) enviado pelo
      WhatsApp; o cliente abre no celular, confere a OS e assina.

O que fica guardado: a imagem da assinatura, nome/documento de quem assinou,
data/hora, IP e navegador, e um resumo da OS no momento da assinatura (itens e
total) com o hash SHA-256 — assim dá para provar o que foi assinado mesmo que
a OS seja alterada depois. A impressão da OS mostra a assinatura.
"""
import base64
import hashlib
import json
import secrets

from flask import Blueprint, request, jsonify, session, render_template_string

from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio, perfil_permitido, _ip_cliente

assinaturas_bp = Blueprint("assinaturas", __name__)

LIMITE_IMAGEM = 400_000       # ~400 KB de base64: sobra para um PNG de assinatura
PREFIXO_PNG = "data:image/png;base64,"
DECLARACAO = ("Declaro que conferi esta Ordem de Serviço e estou de acordo com "
              "os serviços, peças e valores descritos.")


# -------------------------------------------------------------------------
# Auxiliares
# -------------------------------------------------------------------------
def _os(oid):
    return query(
        "SELECT o.id, o.numero, o.cliente_id, o.total, o.desconto, o.eh_orcamento, o.mecanico_id, "
        "c.nome AS cliente_nome, c.cpf_cnpj AS cliente_doc, c.whatsapp AS cliente_whatsapp, "
        "c.telefone AS cliente_telefone, v.placa AS veiculo_placa, v.modelo AS veiculo_modelo "
        "FROM ordens_servico o "
        "LEFT JOIN clientes c ON c.id=o.cliente_id "
        "LEFT JOIN veiculos v ON v.id=o.veiculo_id WHERE o.id=?", (oid,), fetchone=True)


def _resumo(o):
    """Retrato da OS no momento da assinatura (o que o cliente viu e aceitou)."""
    itens = query("SELECT tipo, descricao, quantidade, valor_unitario, subtotal FROM os_itens "
                  "WHERE os_id=? ORDER BY id", (o["id"],))
    return {
        "numero": o.get("numero") or str(o["id"]),
        "cliente": o.get("cliente_nome") or "",
        "veiculo": " ".join(x for x in (o.get("veiculo_modelo"), o.get("veiculo_placa")) if x),
        "itens": [{
            "tipo": i.get("tipo") or "",
            "descricao": i.get("descricao") or "",
            "quantidade": float(i.get("quantidade") or 0),
            "valor_unitario": round(float(i.get("valor_unitario") or 0), 2),
            "subtotal": round(float(i.get("subtotal") or 0), 2),
        } for i in itens],
        "desconto": round(float(o.get("desconto") or 0), 2),
        "total": round(float(o.get("total") or 0), 2),
        "declaracao": DECLARACAO,
    }


def _imagem_valida(img):
    if not isinstance(img, str) or not img.startswith(PREFIXO_PNG) or len(img) > LIMITE_IMAGEM:
        return False
    try:
        dados = base64.b64decode(img[len(PREFIXO_PNG):], validate=True)
    except Exception:
        return False
    return dados[:8] == b"\x89PNG\r\n\x1a\n" and len(dados) > 500


def _gravar(registro_id, o, d, origem):
    """Valida e grava a assinatura. Retorna (ok, erro)."""
    img = d.get("imagem")
    nome = (d.get("nome") or "").strip()[:120]
    documento = (d.get("documento") or "").strip()[:30]
    if not nome:
        return False, "Informe o nome de quem está assinando"
    if not _imagem_valida(img):
        return False, "Assinatura inválida. Assine no quadro e tente de novo."
    resumo = _resumo(o)
    quando = now()
    resumo_json = json.dumps(resumo, ensure_ascii=False, sort_keys=True)
    hash_ = hashlib.sha256(f"{resumo_json}|{nome}|{documento}|{quando}|{img}".encode("utf-8")).hexdigest()
    query("UPDATE os_assinaturas SET status='assinada', nome=?, documento=?, imagem=?, resumo=?, "
          "total_assinado=?, hash=?, origem=?, ip=?, navegador=?, assinado_em=? WHERE id=?",
          (nome, documento, img, resumo_json, resumo["total"], hash_, origem, _ip_cliente(),
           (request.headers.get("User-Agent") or "")[:300], quando, registro_id), commit=True)
    return True, None


def _publico(a, com_imagem=True):
    if not a:
        return None
    r = {k: a.get(k) for k in ("id", "status", "nome", "documento", "total_assinado", "hash",
                               "origem", "ip", "criado_em", "assinado_em", "token")}
    if com_imagem:
        r["imagem"] = a.get("imagem")
    return r


def _pode_acessar(o):
    """Mecânico só mexe nas OS em que é o responsável (mesma regra da OS)."""
    return session.get("perfil") != "mecanico" or o.get("mecanico_id") == session.get("user_id")


# -------------------------------------------------------------------------
# API do sistema (logado)
# -------------------------------------------------------------------------
@assinaturas_bp.route("/api/os/<int:oid>/assinatura", methods=["GET"])
@login_obrigatorio
def obter(oid):
    o = _os(oid)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    if not _pode_acessar(o):
        return jsonify({"erro": "Esta OS pertence a outro mecânico"}), 403
    assinada = query("SELECT * FROM os_assinaturas WHERE os_id=? AND status='assinada' "
                     "ORDER BY id DESC LIMIT 1", (oid,), fetchone=True)
    pendente = query("SELECT * FROM os_assinaturas WHERE os_id=? AND status='pendente' "
                     "ORDER BY id DESC LIMIT 1", (oid,), fetchone=True)
    return jsonify({
        "assinatura": _publico(assinada),
        "pendente": _publico(pendente, com_imagem=False),
        "total_atual": round(float(o.get("total") or 0), 2),
        "cliente_nome": o.get("cliente_nome") or "",
        "cliente_doc": o.get("cliente_doc") or "",
        "cliente_fone": o.get("cliente_whatsapp") or o.get("cliente_telefone") or "",
        "numero": o.get("numero") or str(oid),
    })


def _novo_registro(oid):
    return query("INSERT INTO os_assinaturas (os_id, token, status, usuario_id, criado_em) "
                 "VALUES (?,?,?,?,?)",
                 (oid, secrets.token_urlsafe(24), "pendente", session.get("user_id"), now()),
                 commit=True)["_lastid"]


@assinaturas_bp.route("/api/os/<int:oid>/assinatura/link", methods=["POST"])
@login_obrigatorio
def gerar_link(oid):
    """Gera (ou reaproveita) o link para o cliente assinar no celular."""
    o = _os(oid)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    if not _pode_acessar(o):
        return jsonify({"erro": "Esta OS pertence a outro mecânico"}), 403
    if query("SELECT id FROM os_assinaturas WHERE os_id=? AND status='assinada' LIMIT 1",
             (oid,), fetchone=True):
        return jsonify({"erro": "Esta OS já está assinada. Remova a assinatura para pedir outra."}), 400
    p = query("SELECT id, token FROM os_assinaturas WHERE os_id=? AND status='pendente' "
              "ORDER BY id DESC LIMIT 1", (oid,), fetchone=True)
    if not p:
        rid = _novo_registro(oid)
        p = query("SELECT id, token FROM os_assinaturas WHERE id=?", (rid,), fetchone=True)
        registrar_log(session.get("user_id"), "assinatura_link", f"OS {oid}")
    return jsonify({"ok": True, "token": p["token"], "caminho": f"/assinar/{p['token']}"})


@assinaturas_bp.route("/api/os/<int:oid>/assinatura", methods=["POST"])
@login_obrigatorio
def assinar_balcao(oid):
    """Cliente assina na tela do sistema (balcão)."""
    o = _os(oid)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    if not _pode_acessar(o):
        return jsonify({"erro": "Esta OS pertence a outro mecânico"}), 403
    if query("SELECT id FROM os_assinaturas WHERE os_id=? AND status='assinada' LIMIT 1",
             (oid,), fetchone=True):
        return jsonify({"erro": "Esta OS já está assinada"}), 400
    d = request.get_json(silent=True) or {}
    p = query("SELECT id FROM os_assinaturas WHERE os_id=? AND status='pendente' "
              "ORDER BY id DESC LIMIT 1", (oid,), fetchone=True)
    rid = p["id"] if p else _novo_registro(oid)
    ok, erro = _gravar(rid, o, d, "balcao")
    if not ok:
        return jsonify({"erro": erro}), 400
    registrar_log(session.get("user_id"), "assinatura_balcao", f"OS {oid}")
    return jsonify({"ok": True})


@assinaturas_bp.route("/api/os/<int:oid>/assinatura", methods=["DELETE"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente", "atendente")
def remover(oid):
    """Apaga a assinatura (e links pendentes) para colher de novo."""
    if not query("SELECT id FROM os_assinaturas WHERE os_id=? LIMIT 1", (oid,), fetchone=True):
        return jsonify({"erro": "Esta OS não tem assinatura"}), 404
    query("DELETE FROM os_assinaturas WHERE os_id=?", (oid,), commit=True)
    registrar_log(session.get("user_id"), "assinatura_remover", f"OS {oid}")
    return jsonify({"ok": True})


# -------------------------------------------------------------------------
# Página pública: o cliente assina pelo celular
# -------------------------------------------------------------------------
_PAGINA = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<meta name="robots" content="noindex">
<title>Assinar OS {{ r.numero }} — {{ empresa }}</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f1f4f9;color:#1b2230}
  .wrap{max-width:560px;margin:0 auto;padding:16px}
  .card{background:#fff;border:1px solid #e3e7ef;border-radius:12px;padding:16px;margin-bottom:14px}
  .topo{display:flex;align-items:center;gap:12px}
  .topo img{height:44px;max-width:90px;object-fit:contain}
  h1{font-size:18px;margin:0}
  .sub{color:#5b6475;font-size:13px;margin-top:2px}
  table{width:100%;border-collapse:collapse;font-size:13px}
  td{padding:7px 0;border-bottom:1px solid #eef1f6;vertical-align:top}
  td.v{text-align:right;white-space:nowrap;padding-left:10px}
  .tot{display:flex;justify-content:space-between;font-weight:700;font-size:16px;margin-top:10px}
  .desc{display:flex;justify-content:space-between;color:#5b6475;font-size:13px;margin-top:8px}
  .decl{font-size:14px;line-height:1.5;margin:0 0 12px}
  label{display:block;font-size:13px;font-weight:600;margin:10px 0 4px}
  input{width:100%;padding:11px 12px;border:1px solid #cfd5e1;border-radius:8px;font:inherit;font-size:15px}
  .quadro{position:relative;border:2px dashed #9aa6bd;border-radius:10px;background:#fff;touch-action:none;height:200px}
  .quadro canvas{width:100%;height:100%;display:block;border-radius:8px}
  .quadro span{position:absolute;left:0;right:0;bottom:14px;text-align:center;color:#9aa6bd;font-size:13px;pointer-events:none}
  .acoes{display:flex;gap:10px;margin-top:14px}
  button{flex:1;padding:14px;border-radius:10px;border:0;font:inherit;font-size:15px;font-weight:700;cursor:pointer}
  .limpar{background:#eef1f6;color:#1b2230}
  .ok{background:#1e40af;color:#fff}
  .ok:disabled{opacity:.6}
  .msg{text-align:center;padding:30px 16px}
  .msg img{max-width:100%;border:1px solid #e3e7ef;border-radius:8px;margin-top:12px;background:#fff}
  .erro{color:#b91c1c;font-size:13px;margin-top:8px;min-height:18px}
  .peq{color:#5b6475;font-size:12px;margin-top:10px;line-height:1.4}
</style></head><body><div class="wrap">
  <div class="card topo">
    {% if logo %}<img src="{{ logo }}" alt="">{% endif %}
    <div><h1>{{ empresa }}</h1><div class="sub">Ordem de Serviço {{ r.numero }}{% if r.veiculo %} · {{ r.veiculo }}{% endif %}</div></div>
  </div>

  {% if assinada %}
  <div class="card msg">
    <h2 style="margin:0 0 6px">✅ OS já assinada</h2>
    <div class="sub">Assinada por {{ assinada.nome }} em {{ assinada_em }}.</div>
  </div>
  {% else %}
  <div class="card" id="card-os">
    <div class="sub" style="margin-bottom:6px">Cliente: <b>{{ r.cliente }}</b></div>
    <table>{% for i in r.itens %}
      <tr><td>{{ i.descricao }}{% if i.quantidade != 1 %} <span class="sub">× {{ '%g' % i.quantidade }}</span>{% endif %}</td>
          <td class="v">{{ moeda(i.subtotal) }}</td></tr>{% endfor %}
    </table>
    {% if r.desconto %}<div class="desc"><span>Desconto</span><span>- {{ moeda(r.desconto) }}</span></div>{% endif %}
    <div class="tot"><span>Total</span><span>{{ moeda(r.total) }}</span></div>
  </div>

  <div class="card" id="card-assinar">
    <p class="decl">{{ r.declaracao }}</p>
    <label for="nome">Seu nome</label>
    <input id="nome" value="{{ r.cliente }}" autocomplete="name">
    <label for="doc">CPF ou RG <span class="sub" style="font-weight:400">(opcional)</span></label>
    <input id="doc" inputmode="numeric" value="{{ doc }}">
    <label>Assine com o dedo no quadro</label>
    <div class="quadro"><canvas id="cv"></canvas><span id="dica">assine aqui</span></div>
    <div class="erro" id="erro"></div>
    <div class="acoes">
      <button class="limpar" type="button" onclick="limpar()">Limpar</button>
      <button class="ok" type="button" id="btn" onclick="enviar()">Assinar</button>
    </div>
    <div class="peq">Ao assinar, ficam registrados data, hora, IP e o conteúdo desta OS.</div>
  </div>

  <div class="card msg" id="card-fim" style="display:none">
    <h2 style="margin:0 0 6px">✅ Assinatura registrada</h2>
    <div class="sub">Obrigado! Você já pode fechar esta página.</div>
    <img id="img-fim" alt="Assinatura">
  </div>
  {% endif %}
</div>
{% if not assinada %}
<script>
""" + "{% raw %}" + """
const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
let desenhou = false, ativo = false, ultimo = null;
function ajustar() {
  const r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1;
  const copia = desenhou ? cv.toDataURL() : null;
  cv.width = r.width * d; cv.height = r.height * d;
  ctx.setTransform(d, 0, 0, d, 0, 0);
  ctx.lineWidth = 2.5; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.strokeStyle = "#0b1f4d";
  if (copia) { const im = new Image(); im.onload = () => ctx.drawImage(im, 0, 0, r.width, r.height); im.src = copia; }
}
function ponto(e) { const r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
cv.addEventListener("pointerdown", (e) => { ativo = true; ultimo = ponto(e); cv.setPointerCapture(e.pointerId); e.preventDefault(); });
cv.addEventListener("pointermove", (e) => {
  if (!ativo) return;
  const p = ponto(e);
  ctx.beginPath(); ctx.moveTo(ultimo.x, ultimo.y); ctx.lineTo(p.x, p.y); ctx.stroke();
  ultimo = p; desenhou = true; document.getElementById("dica").style.display = "none"; e.preventDefault();
});
["pointerup", "pointercancel", "pointerleave"].forEach((t) => cv.addEventListener(t, () => { ativo = false; }));
window.addEventListener("resize", ajustar);
ajustar();
function limpar() { desenhou = false; ctx.clearRect(0, 0, cv.width, cv.height); document.getElementById("dica").style.display = ""; }
// Recorta a área desenhada e reduz, para o arquivo ficar pequeno
function imagemFinal() {
  const d = ctx.getImageData(0, 0, cv.width, cv.height).data;
  let x0 = cv.width, y0 = cv.height, x1 = 0, y1 = 0;
  for (let y = 0; y < cv.height; y++) for (let x = 0; x < cv.width; x++)
    if (d[(y * cv.width + x) * 4 + 3] > 0) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  const m = 8, w = Math.min(cv.width, x1 - x0 + 2 * m), h = Math.min(cv.height, y1 - y0 + 2 * m);
  const esc = Math.min(1, 600 / w);
  const out = document.createElement("canvas");
  out.width = Math.round(w * esc); out.height = Math.round(h * esc);
  out.getContext("2d").drawImage(cv, Math.max(0, x0 - m), Math.max(0, y0 - m), w, h, 0, 0, out.width, out.height);
  return out.toDataURL("image/png");
}
async function enviar() {
  const erro = document.getElementById("erro"), btn = document.getElementById("btn");
  const nome = document.getElementById("nome").value.trim();
  erro.textContent = "";
  if (!nome) { erro.textContent = "Informe seu nome."; return; }
  if (!desenhou) { erro.textContent = "Assine no quadro antes de enviar."; return; }
  btn.disabled = true; btn.textContent = "Enviando…";
  const imagem = imagemFinal();
  try {
    const r = await fetch(location.pathname, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nome, documento: document.getElementById("doc").value, imagem }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.erro || "Não foi possível registrar a assinatura.");
    document.getElementById("card-os").style.display = "none";
    document.getElementById("card-assinar").style.display = "none";
    document.getElementById("img-fim").src = imagem;
    document.getElementById("card-fim").style.display = "";
  } catch (e) {
    erro.textContent = e.message; btn.disabled = false; btn.textContent = "Assinar";
  }
}
""" + "{% endraw %}" + """
</script>
{% endif %}
</body></html>"""


def _moeda(v):
    return "R$ " + f"{float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _data_br(txt):
    try:
        d, h = str(txt).split(" ")[:2]
        a, m, dia = d.split("-")
        return f"{dia}/{m}/{a} às {h[:5]}"
    except Exception:
        return txt or ""


@assinaturas_bp.route("/assinar/<token>", methods=["GET", "POST"])
def pagina_publica(token):
    a = query("SELECT * FROM os_assinaturas WHERE token=?", (token,), fetchone=True)
    if not a:
        if request.method == "POST":
            return jsonify({"erro": "Link inválido ou expirado"}), 404
        return ("<center style='font-family:Arial;padding:40px'><h2>Link inválido ou expirado.</h2>"
                "<p>Peça um novo link à oficina.</p></center>"), 404
    o = _os(a["os_id"])
    if not o:
        return "OS não encontrada.", 404

    if request.method == "POST":
        if a.get("status") == "assinada":
            return jsonify({"erro": "Esta OS já foi assinada"}), 400
        ok, erro = _gravar(a["id"], o, request.get_json(silent=True) or {}, "link")
        if not ok:
            return jsonify({"erro": erro}), 400
        registrar_log(a.get("usuario_id"), "assinatura_link_assinada", f"OS {o['id']}")
        return jsonify({"ok": True})

    cfg = {r["chave"]: r["valor"] for r in query(
        "SELECT chave, valor FROM configuracoes WHERE chave IN ('empresa_nome','empresa_logo')")}
    assinada = a if a.get("status") == "assinada" else None
    return render_template_string(
        _PAGINA, r=_resumo(o), empresa=cfg.get("empresa_nome") or "Oficina",
        logo=cfg.get("empresa_logo") or "", doc=o.get("cliente_doc") or "",
        assinada=assinada, assinada_em=_data_br(assinada.get("assinado_em")) if assinada else "",
        moeda=_moeda)
