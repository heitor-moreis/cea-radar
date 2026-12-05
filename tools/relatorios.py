"""Relatórios periódicos do setor (aba "Relatórios" do painel).

Não geram alertas: mostram o mais recente de cada relatório oficial, com link e data
de atualização, e alguns números de referência (CMO do Norte, próxima reunião da ANEEL).
Grava data/relatorios.json. Cada relatório é independente: se um falhar, os outros seguem.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scraper import agora, fmt, get, hoje, limpa, parse_br, sopa  # noqa: E402

ARQ = Path(__file__).resolve().parent.parent / "data" / "relatorios.json"
MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro"]


def _data_ckan(iso: str | None) -> str | None:
    try:
        return fmt(datetime.fromisoformat(iso[:19]).date()) if iso else None
    except ValueError:
        return None


def _ckan(pacote: str) -> dict:
    r = get(f"https://dados.ons.org.br/api/3/action/package_show?id={pacote}")
    return r.json()["result"]


def _modificado_govbr(url: str) -> str | None:
    texto = sopa(url).get_text(" ")
    m = re.findall(r"(?:Modificado em|Atualizado em|última modificação)\s*(\d{2}/\d{2}/\d{4})", texto)
    return m[0] if m else None


# ── relatórios ───────────────────────────────────────────────────────────────

def ons_cmo() -> dict:
    """CMO semanal (ONS, dados abertos): valor médio mais recente do subsistema Norte."""
    pac = _ckan("cmo-semanal")
    ano = str(hoje().year)
    csvs = [r for r in pac["resources"] if (r.get("format") or "").upper() == "CSV" and ano in r["url"]]
    out = {"atualizado_em": _data_ckan(pac.get("metadata_modified"))}
    if csvs:
        texto = get(csvs[-1]["url"], timeout=60).content.decode("utf-8-sig", errors="ignore")
        linhas = list(csv.DictReader(io.StringIO(texto), delimiter=";"))
        if linhas:
            cols = list(linhas[0].keys())
            c_sub = next((c for c in cols if "nom_subsistema" in c.lower() or c.lower() == "id_subsistema"), None)
            c_data = next((c for c in cols if c.lower().startswith("din_")), None)
            c_val = next((c for c in cols if "media" in c.lower() and "cmo" in c.lower()), None) or \
                next((c for c in cols if c.lower().startswith("val_")), None)
            print("  colunas CMO:", cols)
            if c_sub and c_data and c_val:
                norte = [l for l in linhas if re.match(r"^(n|norte)$", (l[c_sub] or "").strip(), re.I)]
                if norte:
                    ult = max(norte, key=lambda l: l[c_data])
                    valor = float(ult[c_val].replace(",", "."))
                    dia = ult[c_data][:10]
                    dia_br = f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}" if re.match(r"\d{4}-\d{2}-\d{2}", dia) else dia
                    out["destaque"] = f"CMO médio do Norte: R$ {valor:,.2f}/MWh (semana de {dia_br})".replace(
                        ",", "X").replace(".", ",").replace("X", ".")
    return out


def ons_cvu() -> dict:
    pac = _ckan("cvu-usitermica")
    return {"atualizado_em": _data_ckan(pac.get("metadata_modified"))}


def ons_geracao_termica() -> dict:
    pac = _ckan("geracao-termica-despacho-2")
    return {"atualizado_em": _data_ckan(pac.get("metadata_modified"))}


def aneel_proxima_reuniao() -> dict:
    """Calendário oficial das Reuniões Públicas Ordinárias (RPO) da Diretoria da ANEEL."""
    s = sopa("https://www.gov.br/aneel/pt-br/reunioes-publicas/calendario")
    tabela = s.find("table")
    if not tabela:
        raise RuntimeError("tabela do calendário não encontrada")
    ano = hoje().year
    datas: list[date] = []
    for tr in tabela.find_all("tr"):
        cel = [limpa(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
        if len(cel) < 2:
            continue
        mes = re.sub(r"[^a-z]", "", cel[0].lower().replace("ç", "c"))
        if mes not in MESES:
            continue
        for d in re.findall(r"\d{1,2}", cel[1]):
            try:
                datas.append(date(ano, MESES.index(mes) + 1, int(d)))
            except ValueError:
                pass
    futuras = sorted(d for d in datas if d >= hoje())
    out = {"atualizado_em": None}
    if futuras:
        out["destaque"] = (f"Próxima reunião pública da Diretoria: {fmt(futuras[0])}. "
                           "A pauta sai alguns dias antes e mostra o que será votado.")
    else:
        out["destaque"] = f"Sem reuniões futuras no calendário de {ano}; o de {ano + 1} ainda não foi publicado."
    return out


def mme_boletim_gas() -> dict:
    """Boletim mensal de acompanhamento da indústria de gás natural (MME): último PDF publicado."""
    base = ("https://www.gov.br/mme/pt-br/assuntos/secretarias/petroleo-gas-natural-e-biocombustiveis/"
            "publicacoes-1/boletim-mensal-de-acompanhamento-da-industria-de-gas-natural")
    out: dict = {"atualizado_em": None}
    for ano in (hoje().year, hoje().year - 1):
        try:
            s = sopa(f"{base}/{ano}", tentativas=1)
        except Exception:  # noqa: BLE001 — pasta do ano ainda não existe
            continue
        links = [a for a in s.find_all("a", href=True) if "boletim" in a["href"].lower() and ".pdf" in a["href"].lower()]
        if links:
            ult = links[-1]
            out["url"] = ult["href"].removesuffix("/view")
            out["destaque"] = "Última edição: " + re.sub(r"(\.pdf)+$", "", limpa(ult.get_text(' ')), flags=re.I)[:120]
            break
    return out


def pagina_govbr(url: str):
    def ler() -> dict:
        return {"atualizado_em": _modificado_govbr(url)}
    return ler


def so_link() -> dict:
    return {"atualizado_em": None}


RELATORIOS = [
    # (id, fonte, título, periodicidade, url, descrição, função)
    ("aneel_reunioes", "ANEEL", "Calendário das Reuniões Públicas da Diretoria", "Quinzenal",
     "https://www.gov.br/aneel/pt-br/reunioes-publicas/calendario",
     "Datas em que a Diretoria vota regras e processos. A pauta de cada reunião antecipa decisões.",
     aneel_proxima_reuniao),
    ("aneel_agenda", "ANEEL", "Agenda Regulatória", "Bienal, com revisões",
     "https://portalrelatorios.aneel.gov.br/agendaRegulatoria/CronogramaReferencialRealizacaoAtividadesRegulatorias",
     "Temas que a ANEEL vai regulamentar e o cronograma previsto de cada um.", so_link),
    ("ons_cmo", "ONS", "Custo Marginal de Operação (CMO) semanal", "Semanal",
     "https://dados.ons.org.br/dataset/cmo-semanal",
     "Referência do custo de operação por subsistema; sinaliza despacho térmico.", ons_cmo),
    ("ons_cvu", "ONS", "CVU das usinas térmicas", "Mensal",
     "https://dados.ons.org.br/dataset/cvu-usitermica",
     "Custo Variável Unitário declarado de cada térmica, usado na ordem de mérito do despacho.", ons_cvu),
    ("ons_ger_termica", "ONS", "Geração térmica por motivo de despacho", "Diária",
     "https://dados.ons.org.br/dataset/geracao-termica-despacho-2",
     "Quanto cada térmica gerou e por quê (mérito, segurança, inflexibilidade).", ons_geracao_termica),
    ("mme_gas", "MME", "Boletim Mensal de Acompanhamento da Indústria de Gás Natural", "Mensal",
     "https://www.gov.br/mme/pt-br/assuntos/secretarias/petroleo-gas-natural-e-biocombustiveis/publicacoes-1/"
     "boletim-mensal-de-acompanhamento-da-industria-de-gas-natural",
     "Oferta, demanda, preços e infraestrutura do gás natural no Brasil.", mme_boletim_gas),
    ("anp_gas", "ANP", "Acompanhamento do mercado de gás natural", "Periódica",
     "https://www.gov.br/anp/pt-br/assuntos/movimentacao-estocagem-e-comercializacao-de-gas-natural/"
     "acompanhamento-do-mercado-de-gas-natural",
     "Preços médios regionais sem tributos e contratos de compra e venda registrados.",
     pagina_govbr("https://www.gov.br/anp/pt-br/assuntos/movimentacao-estocagem-e-comercializacao-de-gas-natural/"
                  "acompanhamento-do-mercado-de-gas-natural")),
    ("anp_agenda", "ANP", "Agenda Regulatória da ANP", "Bienal, com revisões",
     "https://www.gov.br/anp/pt-br/acesso-a-informacao/agenda-regulatoria",
     "Temas de gás natural e combustíveis que a ANP vai regulamentar.",
     pagina_govbr("https://www.gov.br/anp/pt-br/acesso-a-informacao/agenda-regulatoria")),
    ("epe_pde", "EPE", "Plano Decenal de Expansão de Energia (PDE)", "Anual",
     "https://www.epe.gov.br/pt/publicacoes-dados-abertos/publicacoes/plano-decenal-de-expansao-de-energia-pde",
     "Planejamento de 10 anos: espaço para térmicas a gás e expansão no Norte.", so_link),
    ("epe_mercado", "EPE", "Resenha e Boletim do Mercado de Energia Elétrica", "Mensal",
     "https://www.epe.gov.br/pt/publicacoes-dados-abertos/publicacoes/resenha-e-boletim-do-mercado-de-energia-eletrica",
     "Consumo de energia por região e classe.", so_link),
    ("ccee_pld", "CCEE", "Preço de Liquidação das Diferenças (PLD)", "Diária/semanal",
     "https://www.ccee.org.br/precos/painel-precos",
     "Preço da energia no mercado de curto prazo. O site da CCEE bloqueia leitura automática; abra o painel.",
     so_link),
]


def main() -> None:
    saida = []
    for rid, fonte, titulo, periodicidade, url, descricao, func in RELATORIOS:
        item = {"id": rid, "fonte": fonte, "titulo": titulo, "periodicidade": periodicidade, "url": url,
                "descricao": descricao, "atualizado_em": None, "destaque": None, "ok": True, "erro": None}
        try:
            item.update({k: v for k, v in func().items() if v is not None})
        except Exception as e:  # noqa: BLE001
            item["ok"], item["erro"] = False, (str(e)[:200] or type(e).__name__)
        print(f"[{fonte}] {titulo}: {'ok' if item['ok'] else 'FALHA ' + item['erro']}"
              f"{' — ' + item['destaque'] if item.get('destaque') else ''}")
        saida.append(item)
    ARQ.write_text(json.dumps({"gerado_em": agora().strftime("%d/%m/%Y %H:%M"), "relatorios": saida},
                              ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
