"""Envia por e-mail as publicações novas de impacto Crítico e os prazos que vencem em até 15 dias.

Usa a API do Resend (https://resend.com). Só roda se estes segredos existirem no GitHub:
  RESEND_API_KEY   chave da API
  ALERTA_EMAILS    destinatários separados por vírgula
  ALERTA_REMETENTE remetente com domínio verificado no Resend (ex.: radar@seudominio.com.br)
Cada publicação é avisada uma única vez (campo "notificado" no JSON).
"""
import html
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

ARQ = Path(__file__).resolve().parent.parent / "data" / "publicacoes.json"
chave = os.environ.get("RESEND_API_KEY")
destinos = [e.strip() for e in os.environ.get("ALERTA_EMAILS", "").split(",") if e.strip()]
remetente = os.environ.get("ALERTA_REMETENTE") or "CEA Radar <onboarding@resend.dev>"
site = os.environ.get("SITE_URL") or ""

if not chave or not destinos:
    print("Alertas por e-mail não configurados (RESEND_API_KEY / ALERTA_EMAILS). Nada enviado.")
    sys.exit(0)

hoje = datetime.now(timezone(timedelta(hours=-4))).date()


def br(s):
    try:
        d, m, a = (int(x) for x in s.split("/"))
        return date(a, m, d)
    except Exception:
        return None


dados = json.loads(ARQ.read_text(encoding="utf-8"))
pubs = dados.get("publicacoes", [])
novos_criticos = [p for p in pubs if p.get("impacto") == "critico" and not p.get("notificado")]
prazos = sorted(
    [p for p in pubs if p.get("prazo") and br(p["prazo"]) and 0 <= (br(p["prazo"]) - hoje).days <= 15
     and p.get("impacto") in ("critico", "alto")],  # prazo de assunto fora da CEA não gera e-mail
    key=lambda p: br(p["prazo"]),
)
prazos_novos = [p for p in prazos if p.get("notificado_prazo") != p["prazo"]]
falhas = [n for n, s in dados.get("fontes_status", {}).items() if not s.get("ok") and s.get("critica")]

if not novos_criticos and not prazos_novos:
    print("Nada novo para avisar.")
    sys.exit(0)


def linha(p, com_prazo=False):
    extra = ""
    if com_prazo:
        dias = (br(p["prazo"]) - hoje).days
        extra = f" <b>— prazo {html.escape(p['prazo'])} ({dias} dia{'s' if dias != 1 else ''})</b>"
    url = p.get("url", "")
    link = f'<a href="{html.escape(url)}">{html.escape(p["titulo"])}</a>' if url.startswith("https://") else html.escape(p["titulo"])
    motivo = f"<br><small>{html.escape(p['motivo'])}</small>" if p.get("motivo") else ""
    return f"<li>[{html.escape(p['orgao'])}] {link}{extra}{motivo}</li>"


partes = [f"<h2>CEA Radar — alertas de {hoje:%d/%m/%Y}</h2>"]
if prazos:
    partes.append("<h3>Prazos que vencem em até 15 dias</h3><ul>" + "".join(linha(p, True) for p in prazos) + "</ul>")
if novos_criticos:
    partes.append("<h3>Novas publicações críticas</h3><ul>" + "".join(linha(p) for p in novos_criticos) + "</ul>")
if falhas:
    partes.append("<p style='color:#b00'>Atenção: fontes críticas sem coleta agora: " + html.escape(", ".join(falhas)) + "</p>")
if site:
    partes.append(f'<p><a href="{html.escape(site)}">Abrir o painel</a></p>')

r = requests.post(
    "https://api.resend.com/emails",
    headers={"Authorization": f"Bearer {chave}"},
    json={
        "from": remetente,
        "to": destinos,
        "subject": f"CEA Radar: {len(prazos)} prazo(s) próximos, {len(novos_criticos)} crítica(s) nova(s)",
        "html": "\n".join(partes),
    },
    timeout=30,
)
if r.status_code >= 300:
    print(f"Falha ao enviar e-mail: HTTP {r.status_code} {r.text[:300]}")
    sys.exit(0)          # não derruba a coleta por causa do e-mail

for p in novos_criticos:
    p["notificado"] = True
for p in prazos_novos:
    p["notificado_prazo"] = p["prazo"]
ARQ.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"E-mail enviado para {len(destinos)} destinatário(s).")
