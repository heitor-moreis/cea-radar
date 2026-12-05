"""Teste de saúde: falha se alguma fonte crítica estiver fora há 3 coletas seguidas.

O GitHub envia e-mail ao dono do repositório quando um workflow agendado falha,
então isto funciona como alarme mesmo sem serviço de e-mail configurado.
"""
import json
import sys
from pathlib import Path

LIMITE = 3
dados = json.loads((Path(__file__).resolve().parent.parent / "data" / "publicacoes.json").read_text(encoding="utf-8"))
status = dados.get("fontes_status", {})
problemas = []
for nome, s in status.items():
    if not s.get("ok"):
        linha = f"- {nome}: {s.get('falhas_seguidas', 1)} coleta(s) seguida(s) com falha — {s.get('erro')}"
        print(linha)
        if s.get("critica") and s.get("falhas_seguidas", 0) >= LIMITE:
            problemas.append(linha)

ok = sum(1 for s in status.values() if s.get("ok"))
print(f"\nFontes funcionando: {ok}/{len(status)}")
if problemas:
    print("\nFONTES CRÍTICAS FORA DO AR:\n" + "\n".join(problemas))
    sys.exit(1)
print("Saúde ok.")
