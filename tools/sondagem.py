"""Sondagem: baixa o HTML bruto de cada fonte (rodado no GitHub Actions) para depuração."""
import json, re, sys, time
from pathlib import Path
import requests
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
     "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
     "Accept-Language": "pt-BR,pt;q=0.9"}
out = Path("debug"); out.mkdir(exist_ok=True)
resumo = {}
for linha in Path(sys.argv[1]).read_text().splitlines():
    if not linha.strip() or linha.startswith("#"): continue
    nome, url = linha.split(None, 1)
    try:
        r = requests.get(url, headers=H, timeout=40, allow_redirects=True)
        ct = r.headers.get("content-type", "")
        resumo[nome] = {"url": url, "status": r.status_code, "final": r.url, "ct": ct, "len": len(r.content)}
        if "pdf" in ct:
            (out / f"{nome}.pdf").write_bytes(r.content[:3_000_000])
        else:
            (out / f"{nome}.txt").write_text(r.text[:800_000], encoding="utf-8")
    except Exception as e:
        resumo[nome] = {"url": url, "erro": str(e)[:300]}
    print(nome, resumo[nome].get("status"), resumo[nome].get("len"), resumo[nome].get("erro", ""))
    time.sleep(1)
(out / "_resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
