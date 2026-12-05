"""
CEA Radar — coleta diária de publicações regulatórias.

O que este script faz:
1. Visita cada fonte (feeds RSS, APIs dos portais e páginas HTML).
2. Guarda só o que é relevante para a CEA, segundo config/palavras_chave.json.
3. Grava a DATA REAL de cada publicação (não a data da coleta).
4. Procura PRAZOS reais no texto ("até 11/12", "encerrando-se em 17/01/2027"...).
5. Classifica o impacto pelos critérios do painel (Crítico, Alto, Médio, Baixo).
6. Junta com o histórico anterior (data/publicacoes.json), sem duplicar.
7. Registra o estado de cada fonte (ok/falha, itens, erro) para o painel e o teste de saúde.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

RAIZ = Path(__file__).resolve().parent
ARQ_SAIDA = RAIZ / "data" / "publicacoes.json"
ARQ_PALAVRAS = RAIZ / "config" / "palavras_chave.json"

MANAUS_TZ = timezone(timedelta(hours=-4))
DIAS_HISTORICO = 120          # publicações mais antigas que isso saem do painel
MAX_PUBLICACOES = 800
REGRAS_VERSAO = 5             # suba este número ao mudar filtros/classificação: o histórico antigo é refeito
IDADE_MAX_NOVA = 45           # na 1ª vez que vemos um item, ignorar se tiver mais de 45 dias

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}

SESSAO = requests.Session()
SESSAO.headers.update(HEADERS)


def agora() -> datetime:
    return datetime.now(tz=MANAUS_TZ)


def hoje() -> date:
    return agora().date()


def fmt(d: date | None) -> str | None:
    return d.strftime("%d/%m/%Y") if d else None


def parse_br(s: str | None) -> date | None:
    if not s:
        return None
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def limpa(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


# ════════════════════════════════════════════════════════════════════════════
# PALAVRAS-CHAVE E RELEVÂNCIA
# ════════════════════════════════════════════════════════════════════════════

def _compila(termo: str) -> re.Pattern:
    """Siglas (todas maiúsculas) respeitam maiúsculas; o resto ignora maiúsculas e acentos."""
    if re.fullmatch(r"[A-Z0-9\-/ ]+", termo) and any(c.isalpha() for c in termo):
        return re.compile(r"(?<![\w-])" + re.escape(termo) + r"(?![\w-])")
    return re.compile(r"(?<!\w)" + re.escape(sem_acento(termo.lower())) + r"(?!\w)")


def carregar_palavras() -> list[dict]:
    dados = json.loads(ARQ_PALAVRAS.read_text(encoding="utf-8"))
    palavras = []
    for p in dados["palavras"]:
        pads = [(_compila(t), t.isupper() or bool(re.fullmatch(r"[A-Z0-9\-/ ]+", t))) for t in p["termos"]]
        palavras.append({"t": p["t"], "cat": p["cat"], "pads": pads})
    return palavras


PALAVRAS = carregar_palavras()

# Termos do setor: tornam relevante uma publicação de órgão do setor de energia/gás
SETOR = [_compila(t) for t in [
    "energia elétrica", "energia", "eletricidade", "gás natural", "gás", "combustível", "combustíveis",
    "petróleo", "biocombustível", "biocombustíveis", "termelétrica", "termoelétrica", "geração", "transmissão",
    "distribuição de energia", "distribuidora", "hidrelétrica", "usina", "leilão", "tarifa", "tarifas",
    "regulação", "regulatório", "regulatória", "outorga", "concessão", "concessionária", "armazenamento",
    "hidrogênio", "gnl", "glp", "amazonas", "manaus", "sistema elétrico", "consumidor livre",
]]

# Menção direta à CEA ou ao seu entorno imediato (sobe o impacto em um nível)
DIRETO_CEA = [_compila(t) for t in [
    "CEA", "termoelétrica do amazonas", "termelétrica do amazonas", "sistema isolado", "sistemas isolados",
    "urucu", "coari", "cigás", "amazonas energia", "âmbar energia",
]]


def _texto_norm(texto: str) -> tuple[str, str]:
    """(texto original para siglas, texto minúsculo sem acento para o resto)"""
    return texto, sem_acento(texto.lower())


def casa(pad_info, original: str, norm: str) -> bool:
    pad, sigla = pad_info
    return bool(pad.search(original if sigla else norm))


def palavras_encontradas(texto: str) -> list[dict]:
    original, norm = _texto_norm(texto)
    achadas = []
    for p in PALAVRAS:
        if any(casa(pi, original, norm) for pi in p["pads"]):
            achadas.append(p)
    return achadas


def tem_setor(texto: str) -> bool:
    norm = sem_acento(texto.lower())
    return any(p.search(norm) for p in SETOR)


def menciona_cea(texto: str) -> bool:
    original, norm = _texto_norm(texto)
    for p in DIRETO_CEA:
        alvo = original if p.pattern.startswith("(?<![\\w-])") else norm
        if p.search(alvo):
            return True
    return False


# ════════════════════════════════════════════════════════════════════════════
# PRAZOS
# ════════════════════════════════════════════════════════════════════════════

MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
    "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}
_MES_RE = "|".join(MESES)

# Palavras que indicam que a data ao lado é um prazo a cumprir
CONTEXTO_PRAZO = re.compile(
    r"prazo|contribuic|inscric|encerr|recebe|receber|envio|enviad|propostas|manifesta|"
    r"sugest|ate o dia|ate as|ate a data|termina|vigora ate|periodo de|audiencia publica|"
    r"sessao publica|data limite|limite para|prorrog|\bate\b|periodo|vigencia|vigor|a partir de",
)

DATA_NUM = re.compile(r"(\d{1,2})\s*(?:º|°|o)?\s*/\s*(\d{1,2})(?:\s*/\s*(\d{2,4}))?")
DATA_EXT = re.compile(r"(\d{1,2})\s*(?:º|°|o)?\s+de\s+(" + _MES_RE + r")(?:\s+de\s+(\d{4}))?")
PRAZO_DIAS = re.compile(r"prazo de (\d{1,3}) dias")


def _monta_data(d: int, m: int, a: int | None, base: date) -> date | None:
    ano = a if a else base.year
    if ano < 100:
        ano += 2000
    try:
        dt = date(ano, m, d)
    except ValueError:
        return None
    if not a and dt < base - timedelta(days=15):
        # Sem ano e já passou: só é do ano seguinte se ficar perto (ex.: texto de dezembro
        # citando "até 15 de janeiro"). Senão é um fato passado ("a contar de 9 de setembro").
        try:
            prox = date(ano + 1, m, d)
        except ValueError:
            return None
        return prox if (prox - base).days <= 120 else dt
    return dt


def extrair_prazo(texto: str, data_pub: date | None) -> dict | None:
    """Procura um prazo real no texto. Retorna {'data','trecho','estimado'} ou None.

    Regras:
    - Só vale a data que tem, logo antes dela, palavras de prazo (prazo, contribuições,
      inscrições, encerra, até, período, audiência...).
    - Em intervalos ("07/12/2026 a 21/12/2026") vale a data final.
    - Ignora datas anteriores à publicação (fatos passados) e datas a mais de 400 dias.
    - Entre várias datas futuras, fica com a mais próxima (é a próxima ação a tomar).
    - "prazo de 45 dias" sem data explícita vira prazo ESTIMADO a partir da publicação.
    """
    if not texto:
        return None
    texto = unicodedata.normalize("NFC", texto)
    base = data_pub or hoje()
    norm = sem_acento(texto.lower())
    if len(norm) != len(texto):                      # garante índices alinhados
        texto = norm
    candidatos: list[tuple[date, str]] = []
    achados = [(m, "num") for m in DATA_NUM.finditer(norm)] + [(m, "ext") for m in DATA_EXT.finditer(norm)]
    for m, tipo in achados:
        if tipo == "num":
            d, mth = int(m.group(1)), int(m.group(2))
            if not (1 <= d <= 31 and 1 <= mth <= 12):
                continue
            a = int(m.group(3)) if m.group(3) else None
        else:
            d, mth, a = int(m.group(1)), MESES[m.group(2)], (int(m.group(3)) if m.group(3) else None)
        antes = norm[max(0, m.start() - 110):m.start()]
        depois = norm[m.end():m.end() + 12]
        if re.match(r"\s*(a|ate|-|–|e)\s+\d", depois):
            continue                                 # início de intervalo: vale a data final
        if not CONTEXTO_PRAZO.search(antes) and not re.search(r"\bate\s*(o dia\s*)?$", antes):
            continue
        dt = _monta_data(d, mth, a, base)
        if dt:
            trecho = texto[max(0, m.start() - 110):m.end() + 90]
            candidatos.append((dt, trecho))
    minimo = base + timedelta(days=1) if data_pub else base
    futuros = sorted([c for c in candidatos if minimo <= c[0] <= base + timedelta(days=400)], key=lambda c: c[0])
    if futuros:
        # prazo prorrogado/estendido: o texto cita o prazo antigo e o novo; vale o novo (o maior)
        prorrogado = re.search(r"prorrog|estend|ganhar|ganham|novo prazo|adiad", norm)
        dt, trecho = futuros[-1] if prorrogado else futuros[0]
        trecho = limpa(trecho)
        trecho = trecho[trecho.find(" ") + 1:] if len(trecho) > 140 else trecho
        trecho = trecho[: trecho.rfind(" ")] if len(trecho) > 180 else trecho
        return {"data": fmt(dt), "trecho": trecho[:240], "estimado": False}
    m = PRAZO_DIAS.search(norm)
    if m and data_pub:
        dias = int(m.group(1))
        if 1 <= dias <= 180:
            i = m.start()
            return {
                "data": fmt(data_pub + timedelta(days=dias)),
                "trecho": limpa(texto[max(0, i - 80): i + 120])[:240],
                "estimado": True,
            }
    return None


# ════════════════════════════════════════════════════════════════════════════
# CLASSIFICAÇÃO DE IMPACTO (regras rígidas, versão 4)
#   Cada publicação é lida em três perguntas:
#     1. Relevância: o assunto é da atuação da CEA (geração termelétrica, gás natural,
#        mercado de energia, tributos do setor, licenciamento, segurança) ou cita a CEA/entorno?
#     2. Natureza: é consulta/audiência, regra nova ou alterada, tarifa, leilão aberto,
#        notícia comum ou notícia institucional?
#     3. Prazo: o texto traz uma data real para agir (contribuir, se adequar, transição)?
#   Crítico: relevante + consulta, regra, tarifa ou leilão + prazo ativo no texto.
#   Alto:    relevante + regra/consulta/tarifa sem prazo no texto (avaliar internamente),
#            ou relevante + outra publicação com prazo ativo.
#   Médio:   notícia relevante sem ação, consulta encerrada, ou consulta/regra fora da
#            atuação da CEA que ainda tem prazo (fica visível, sem alarme).
#   Baixo:   notícia institucional, ato individual de outra empresa, assunto fora do setor.
#   O motivo da classificação vai junto ("motivo") e aparece no painel.
# ════════════════════════════════════════════════════════════════════════════

ORDEM = ["baixo", "medio", "alto", "critico"]

# Categorias de palavras-chave que, sozinhas, provam relação com a atividade da CEA
CATS_SETOR = {"Gás Natural", "Energia Elétrica", "Tributação", "Licenciamento Ambiental", "Segurança"}
PALAVRAS_SETOR_EXTRA = {"Tarifa da Cigás", "Revisão tarifária da Cigás"}


def _re(*termos: str) -> re.Pattern:
    return re.compile("|".join(termos))


R_CONSULTA = _re(r"consultas? publicas?", r"audiencias? publicas?", r"consulta e audiencia", r"consulta previa",
                 r"tomada de subsidios", r"minuta de (resolucao|norma|portaria)", r"proposta de resolucao",
                 r"contribuicoes", r"chamada publica")
R_NORMA = _re(r"\bresolucao\b", r"\bdecreto\b", r"\blei\b", r"\bportaria\b", r"instrucao normativa",
              r"medida provisoria", r"novas? regras?", r"estabelece", r"\baltera\b", r"regulament",
              r"define (regras|criterios|procedimentos)", r"aprova (regras|medidas|norma|procedimentos)",
              r"disciplina", r"dispoe sobre", r"entra em vigor", r"revoga")
R_TARIFA = _re(r"revisao tarifaria", r"reajuste (tarifario|das tarifas|da tarifa)", r"tabelas? tarifarias?",
               r"homologa\w* .{0,40}tarif", r"tarifa de gas", r"tarifas? da cigas")
R_LEILAO_ABERTO = _re(r"edital", r"cadastramento", r"habilitacao", r"inscricoes? (para|no|do) leilao",
                      r"diretrizes (do|para o) leilao", r"sistematica do leilao")
R_TRANSICAO = _re(r"periodo de transicao", r"regras? de transicao", r"prazo (de|para) (a )?adequac",
                  r"deverao (se )?adequar", r"terao (ate|prazo)", r"entra(ra)? em vigor", r"vigencia a partir",
                  r"produz\w* efeitos? a partir", r"prazo para (o )?cumprimento", r"prazo para implementa",
                  r"a partir de \d")
# Títulos de notícia institucional (sem efeito regulatório): ficam em Baixo
R_INSTITUCIONAL = _re(r"\bcelebra", r"\bconquista", r"\bparticipa", r"\bvisita", r"\bsimulado", r"\brecorde",
                      r"homenage", r"\breconhece", r"premi", r"\blanca", r"\bevento\b", r"seminario", r"workshop",
                      r"webinar", r"\bfeira\b", r"aniversario", r"\bdestaca", r"\bdefende", r"\bentrevista",
                      r"\bescolas?\b", r"estudantes", r"universitarios", r"cooperacao", r"\bdialogo", r"\bcompartilha",
                      r"fortalece presenca", r"intervencao na", r"\bobras? na\b", r"apreende", r"recertifica",
                      r"monitora restabelecimento", r"encontro do pld", r"confira a apresentacao")
# Fiscalização/multa aplicada a terceiros (queimadas, apreensões): não muda regra para a CEA
R_FISCALIZACAO_TERCEIROS = _re(r"\bmultad[oa]s?\b", r"aplica .{0,40}multas?", r"\bqueimadas?\b", r"\bembargad",
                               r"desmatamento", r"\bautuad[oa]s?\b", r"operac(ao|oes) .{0,40}(fiscaliza|estiagem)")
R_RESULTADO = _re(r"resultados?", r"\bcontrata\b", r"\bnegocia\b", r"realizado", r"\bdivulga", r"retomado",
                  r"balanco", r"dados consolidados", r"\bproducao de petroleo")
# Ato que concede algo a uma empresa específica (que não é a CEA)
R_ATO_INDIVIDUAL = _re(r"conced\w+ .{0,60}a (sociedade empresaria|empresa)", r"\ba sociedade empresaria",
                       r"autoriza a empresa", r"outorga a empresa")
# Reajuste/revisão de distribuidora de energia de outro estado
R_OUTRA_DISTRIBUIDORA = _re(r"\b(equatorial|enel|cemig|light|copel|celesc|cpfl|energisa|coelba|celpe|cosern|"
                            r"neoenergia|edp|rge|elektro|ceee|cea equatorial|roraima energia|eletropaulo|"
                            r"sulgipe|dmed|celpa|cemar|ceal|amapa)\b")
R_FORA_ESCOPO = _re(r"revend\w+ de combustiveis", r"postos? (de|revendedor)", r"abastecimento de combustiveis",
                    r"agentes do abastecimento", r"fidelidade a bandeira", r"qualidade dos combustiveis",
                    r"\bbiodiesel\b", r"\betanol\b", r"\bquerosene\b", r"lubrificantes", r"\bglp\b",
                    r"queima e perda de petroleo", r"conteudo local", r"oferta permanente", r"\bblocos?\b",
                    r"pre-?sal", r"royalties", r"transporte rodoviario", r"passageiros", r"saneamento",
                    r"luz do povo", r"tarifa social", r"\bprocel\b")
R_GENERICO_TITULO = re.compile(r"^(consulta e audiencia publicas?|consulta publica|audiencia publica|"
                               r"doe-am n[oº°]? ?\d+ — (despacho|portaria|aviso|resolucao|decreto))[^—]*$")
R_LOCAL = re.compile(r"\bamazonas\b|\bmanaus\b")
NOME_NIVEL = {"critico": "Crítico", "alto": "Alto", "medio": "Médio", "baixo": "Baixo"}


def _algum(pads, texto_norm: str) -> bool:
    return any(p.search(texto_norm) for p in pads)


def relevancia(titulo: str, texto: str, achadas: list[dict], federal: bool) -> tuple[str, str]:
    """('direta'|'setor'|'fora', explicação curta)"""
    # Menção direta só conta no título/resumo; citação solta no corpo da notícia não basta
    completo = f"{titulo} {texto[:600]}"
    original, norm = _texto_norm(completo)
    for p in DIRETO_CEA:
        m = p.search(original if p.pattern.startswith("(?<![\\w-])") else norm)
        if m:
            trecho = completo[m.start():m.end()] if len(norm) == len(completo) else m.group(0)
            return "direta", f"cita diretamente a CEA ou o seu entorno ({trecho})"
    setor = [p["t"] for p in achadas if p["cat"] in CATS_SETOR or p["t"] in PALAVRAS_SETOR_EXTRA]
    if setor:
        return "setor", "trata de " + ", ".join(setor[:3])
    if federal and R_LOCAL.search(sem_acento(titulo.lower())) and tem_setor(titulo):
        return "setor", "assunto federal do setor que toca o Amazonas"
    return "fora", "assunto fora da atuação da CEA"


def classificar(titulo: str, texto: str, prazo: dict | None, data_pub: date | None,
                achadas: list[dict] | None = None, federal: bool = False) -> tuple[str, str]:
    """Devolve (nível, motivo em uma frase)."""
    achadas = achadas or []
    norm_t = sem_acento(titulo.lower())
    norm = sem_acento((titulo + " " + texto).lower())
    # Títulos genéricos ("Consulta e Audiência Públicas nº 30/2026", "DOE-AM nº ... — DESPACHO")
    # são decididos pelo texto do ato; os demais, pelo título.
    base = norm[:1500] if R_GENERICO_TITULO.search(norm_t) else norm_t

    prazo_dt = parse_br(prazo["data"]) if prazo else None
    prazo_ativo = bool(prazo_dt and prazo_dt >= hoje())
    recente = bool(data_pub is None or (hoje() - data_pub).days <= 45)
    txt_prazo = f"prazo{' estimado' if prazo and prazo.get('estimado') else ''} até {prazo['data']}" if prazo else ""

    rel, por_que = relevancia(titulo, texto, achadas, federal)
    if rel == "setor" and (R_FORA_ESCOPO.search(base) or R_FORA_ESCOPO.search(norm_t)):
        rel, por_que = "fora", "o tema principal é de outro segmento (" + \
            (R_FORA_ESCOPO.search(base) or R_FORA_ESCOPO.search(norm_t)).group(0) + ")"
    if rel != "direta" and R_ATO_INDIVIDUAL.search(norm[:600]):
        return "baixo", "Ato individual de outra empresa; não altera regras para a CEA."
    if R_TARIFA.search(base) and rel != "direta" and R_OUTRA_DISTRIBUIDORA.search(norm_t):
        return "baixo", "Tarifa de distribuidora de outro estado; não afeta a CEA."

    if rel != "direta" and R_FISCALIZACAO_TERCEIROS.search(norm_t):
        return "baixo", "Fiscalização ou multa aplicada a terceiros; não altera regras para a CEA."
    if R_INSTITUCIONAL.search(norm_t) and not (R_CONSULTA.search(norm_t) or R_NORMA.search(norm_t)):
        return "baixo", "Notícia institucional, sem regra nova nem prazo para a empresa."

    if R_CONSULTA.search(base):
        natureza = "consulta"
    elif R_TARIFA.search(base):
        natureza = "tarifa"
    elif (re.search(r"leilao", base) and R_LEILAO_ABERTO.search(norm) and prazo_ativo
          and not R_RESULTADO.search(norm_t) and not re.search(r"nota a imprensa", norm_t)):
        natureza = "leilao"
    elif R_NORMA.search(base) and not R_RESULTADO.search(norm_t):
        natureza = "norma"
    else:
        natureza = "noticia"
    if re.search(r"bandeira tarifaria", norm_t):
        natureza = "noticia"                     # bandeira do mês: informativo para o gerador
    if re.search(r"agenda regulatoria", norm_t) and natureza == "consulta":
        natureza = "agenda"                      # planejamento do regulador, não muda regra agora
    transicao = bool(R_TRANSICAO.search(norm))

    rotulo = {"consulta": "Consulta/audiência pública", "tarifa": "Mudança de tarifa", "leilao": "Leilão com inscrição aberta",
              "norma": "Regra nova ou alterada", "agenda": "Consulta sobre a agenda regulatória", "noticia": "Notícia"}[natureza]

    if rel == "fora":
        if natureza in ("consulta", "norma", "tarifa", "agenda", "leilao") and prazo_ativo:
            return "medio", f"{rotulo} com {txt_prazo}, mas {por_que}."
        return "baixo", f"{rotulo}; {por_que}."

    acionavel = natureza in ("consulta", "norma", "tarifa", "leilao")
    if acionavel and prazo_ativo:
        extra = " (período de transição/adequação)" if natureza == "norma" and transicao else ""
        return "critico", f"{rotulo}{extra} com {txt_prazo}; {por_que}."
    if acionavel and prazo_dt and not prazo_ativo:
        return "medio", f"{rotulo} com prazo encerrado em {prazo['data']}; {por_que}."
    if acionavel and recente:
        if natureza == "consulta":
            return "alto", f"{rotulo} sem prazo identificado no texto (confira na fonte); {por_que}."
        if transicao:
            return "alto", f"{rotulo} com regra de vigência/transição sem data no texto; {por_que}. Avaliar adequação."
        return "alto", f"{rotulo}; {por_que}. Avaliar impacto interno."
    if acionavel:
        return "medio", f"{rotulo} antiga (mais de 45 dias), sem prazo ativo; {por_que}."
    if natureza == "agenda":
        return ("medio", f"{rotulo} com {txt_prazo}; {por_que}.") if prazo_ativo else \
               ("baixo", f"{rotulo} sem prazo ativo; {por_que}.")
    if prazo_ativo and rel == "direta":
        return "alto", f"Publicação com {txt_prazo}; {por_que}."
    if prazo_ativo:
        return "medio", f"Notícia com data citada ({prazo['data']}), sem regra nova; {por_que}."
    return "medio", f"Notícia do setor, sem regra nova nem prazo; {por_que}."


def gerar_tags(texto: str, impacto: str, achadas: list[dict]) -> list[str]:
    norm = sem_acento(texto.lower())
    tags = [impacto]
    cats = {p["cat"] for p in achadas}
    if "Energia Elétrica" in cats or re.search(r"energia|eletric|termeletric|geracao", norm):
        tags.append("energia")
    if "Gás Natural" in cats or re.search(r"\bgas\b|gasoduto|cigas|urucu", norm):
        tags.append("gas")
    if "Consultas e Audiências" in cats:
        tags.append("consulta")
    if "Tarifas e Regulação" in cats or re.search(r"tarifa|reajuste", norm):
        tags.append("tarifa")
    if "Licenciamento Ambiental" in cats or re.search(r"ambient|ibama|licenciamento", norm):
        tags.append("ambiental")
    if "Segurança" in cats:
        tags.append("seguranca")
    if "Tributação" in cats:
        tags.append("tributacao")
    return list(dict.fromkeys(tags))


# ════════════════════════════════════════════════════════════════════════════
# ACESSO HTTP
# ════════════════════════════════════════════════════════════════════════════

class FalhaFonte(Exception):
    pass


def get(url: str, timeout: int = 30, tentativas: int = 3, **kw) -> requests.Response:
    ultimo = None
    for t in range(tentativas):
        try:
            if t:
                time.sleep(2 * t)
            r = SESSAO.get(url, timeout=timeout, allow_redirects=True, **kw)
            if r.status_code == 200:
                return r
            ultimo = f"HTTP {r.status_code}"
            if r.status_code in (401, 403, 404):
                break
        except requests.RequestException as e:
            ultimo = type(e).__name__
    raise FalhaFonte(f"{ultimo} em {url}")


def sopa(url: str, **kw) -> BeautifulSoup:
    return BeautifulSoup(get(url, **kw).text, "html.parser")


def texto_artigo(url: str) -> tuple[str, date | None]:
    """Abre a página da notícia e devolve (texto principal, data de publicação se achar)."""
    try:
        s = sopa(url, tentativas=2)
    except FalhaFonte:
        return "", None
    data = None
    for meta in ("article:published_time", "og:published_time", "DC.date.issued", "dcterms.created"):
        el = s.find("meta", attrs={"property": meta}) or s.find("meta", attrs={"name": meta})
        if el and el.get("content"):
            data = _data_iso(el["content"])
            if data:
                break
    if not data:
        el = s.find("time", attrs={"datetime": True})
        if el:
            data = _data_iso(el["datetime"]) or parse_br(el["datetime"])
    if not data:
        m = re.search(r"Publicado em\s*(\d{2}/\d{2}/\d{4})", s.get_text(" "))
        if m:
            data = parse_br(m.group(1))
    for lixo in s(["script", "style", "nav", "header", "footer", "aside", "form"]):
        lixo.decompose()
    for sel in ["#parent-fieldname-text", ".entry-content", "article .content", "article", ".post-content",
                ".noticia-conteudo", "main", "#content-core", "#content"]:
        el = s.select_one(sel)
        if el:
            t = limpa(el.get_text(" "))
            if len(t) > 150:
                return t[:4000], data
    return limpa(" ".join(p.get_text(" ") for p in s.find_all("p")))[:4000], data


def _data_iso(s: str) -> date | None:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


# ════════════════════════════════════════════════════════════════════════════
# MONTAGEM DE PUBLICAÇÕES
# ════════════════════════════════════════════════════════════════════════════

FEDERAIS = {"DOU", "ANEEL", "ANP", "ANP — Consultas", "MME", "MME — Portarias", "EPE", "IBAMA", "ANA", "CCEE",
            "ONS", "ONS — Consultas"}


class Fonte:
    """Uma fonte monitorada. `exige_palavra=True` quando o órgão não é do setor
    (ex.: Prefeitura, SEFAZ): aí só entra o que casar com as palavras-chave."""

    def __init__(self, nome: str, tema: str, url: str, coletor, exige_palavra: bool = False,
                 critica: bool = False, ler_artigo: bool = True, limite: int = 15):
        self.nome, self.tema, self.url = nome, tema, url
        self.coletor, self.exige_palavra, self.critica = coletor, exige_palavra, critica
        self.ler_artigo, self.limite = ler_artigo, limite


def montar(fonte: Fonte, titulo: str, url: str, data_pub: date | None, resumo: str = "",
           texto: str | None = None, tipo: str | None = None) -> dict | None:
    titulo = limpa(titulo)
    resumo = limpa(resumo)
    if len(titulo) < 12:
        return None
    base = f"{titulo} {resumo}"
    achadas = palavras_encontradas(base)
    if fonte.exige_palavra and not achadas:
        return None
    if not fonte.exige_palavra and not achadas and not tem_setor(base):
        return None
    if data_pub and (hoje() - data_pub).days > IDADE_MAX_NOVA:
        return None
    if texto is None and fonte.ler_artigo and url:
        texto, data_art = texto_artigo(url)
        data_pub = data_pub or data_art
        time.sleep(0.5)
    texto = limpa(texto or "")
    completo = f"{titulo}. {resumo}. {texto}"
    achadas = palavras_encontradas(completo)
    if fonte.exige_palavra and not achadas:
        return None
    prazo = extrair_prazo(f"{titulo}. {resumo}. {texto}", data_pub)
    impacto, motivo = classificar(titulo, f"{resumo} {texto}", prazo, data_pub, achadas, fonte.nome in FEDERAIS)
    desc = resumo or texto[:500]
    pub = {
        "id": hashlib.sha1(url.encode("utf-8")).hexdigest()[:12],
        "titulo": titulo[:220],
        "orgao": fonte.nome,
        "tema": fonte.tema,
        "data": fmt(data_pub) or fmt(hoje()),
        "data_estimada": data_pub is None,
        "impacto": impacto,
        "motivo": motivo,
        "tags": gerar_tags(completo, impacto, achadas),
        "palavras": [p["t"] for p in achadas][:8],
        "url": url,
        "desc": desc[:600],
        "prazo": prazo["data"] if prazo else None,
        "prazo_trecho": prazo["trecho"] if prazo else None,
        "prazo_estimado": prazo["estimado"] if prazo else False,
        "coletado_em": agora().strftime("%d/%m/%Y %H:%M"),
        "regras": REGRAS_VERSAO,
    }
    if tipo:
        pub["tipo"] = tipo
    return pub


# ════════════════════════════════════════════════════════════════════════════
# COLETORES GENÉRICOS
# ════════════════════════════════════════════════════════════════════════════

def coletor_rss(url_feed: str):
    def coletar(f: Fonte) -> tuple[list[dict], int]:
        r = get(url_feed)
        raiz = ET.fromstring(r.content)
        itens = raiz.findall(".//item")
        pubs = []
        for it in itens[: f.limite]:
            titulo = it.findtext("title") or ""
            link = (it.findtext("link") or "").strip()
            data = None
            if it.findtext("pubDate"):
                try:
                    data = parsedate_to_datetime(it.findtext("pubDate")).astimezone(MANAUS_TZ).date()
                except (TypeError, ValueError):
                    data = None
            resumo = BeautifulSoup(it.findtext("description") or "", "html.parser").get_text(" ")
            conteudo = it.find("{http://purl.org/rss/1.0/modules/content/}encoded")
            texto = BeautifulSoup(conteudo.text, "html.parser").get_text(" ") if conteudo is not None and conteudo.text else None
            p = montar(f, titulo, link, data, resumo[:600], texto)
            if p:
                pubs.append(p)
        return pubs, len(itens)
    return coletar


def coletor_govbr_lista(url_lista: str):
    """Portais gov.br clássicos (ANP, MME, ANA, IBAMA): <ul class="noticias"><li>…"""
    def coletar(f: Fonte) -> tuple[list[dict], int]:
        s = sopa(url_lista)
        itens = s.select("ul.noticias > li")
        if not itens:
            raise FalhaFonte("estrutura da página mudou (lista de notícias não encontrada)")
        pubs = []
        for li in itens[: f.limite]:
            a = li.select_one("h2.titulo a") or li.find("a", href=True)
            if not a:
                continue
            data = parse_br(li.select_one(".data").get_text() if li.select_one(".data") else "")
            desc_el = li.select_one(".descricao")
            resumo = desc_el.get_text(" ") if desc_el else ""
            resumo = re.sub(r"^\s*\d{2}/\d{2}/\d{4}\s*-?\s*", "", limpa(resumo))
            p = montar(f, a.get_text(" "), a["href"], data, resumo)
            if p:
                pubs.append(p)
        return pubs, len(itens)
    return coletar


def coletor_google_news(consulta: str):
    """Plano B para sites que bloqueiam o servidor de coleta: busca no Google Notícias
    só as notícias do próprio site oficial (site:dominio)."""
    def coletar(f: Fonte) -> tuple[list[dict], int]:
        url = ("https://news.google.com/rss/search?q=" + quote(consulta + " when:14d")
               + "&hl=pt-BR&gl=BR&ceid=BR:pt-419")
        r = get(url)
        raiz = ET.fromstring(r.content)
        itens = raiz.findall(".//item")
        pubs = []
        for it in itens[: f.limite]:
            titulo = it.findtext("title") or ""
            for _ in range(3):
                titulo = re.sub(r"\s+[-–|]\s+(ONS|CCEE|TAG|Seinfra|Operador Nacional do Sistema El[ée]trico)\s*$", "", titulo, flags=re.I)
            if len(titulo) < 35 or re.search(r"Manual de Procedimentos|^Operador Nacional", titulo):
                continue
            data = None
            try:
                data = parsedate_to_datetime(it.findtext("pubDate")).astimezone(MANAUS_TZ).date()
            except (TypeError, ValueError):
                pass
            resumo = BeautifulSoup(it.findtext("description") or "", "html.parser").get_text(" ")
            p = montar(f, titulo, (it.findtext("link") or "").strip(), data, resumo, texto="")
            if p:
                p["via"] = "Google Notícias"
                pubs.append(p)
        return pubs, len(itens)
    return coletar


def com_plano_b(principal, reserva):
    def coletar(f: Fonte):
        try:
            return principal(f)
        except (FalhaFonte, ET.ParseError) as e:
            pubs, n = reserva(f)
            if not pubs and not n:
                raise FalhaFonte(f"{e}; plano B também sem resultado")
            return pubs, n
    return coletar


# ════════════════════════════════════════════════════════════════════════════
# COLETORES ESPECÍFICOS
# ════════════════════════════════════════════════════════════════════════════

ORGAOS_DOU = [
    "Agência Nacional de Energia Elétrica", "Agência Nacional do Petróleo", "Ministério de Minas e Energia",
    "Instituto Brasileiro do Meio Ambiente", "Câmara de Comercialização de Energia Elétrica",
    "Operador Nacional do Sistema Elétrico", "Empresa de Pesquisa Energética", "Ministério do Meio Ambiente",
    "Ministério do Trabalho",
]


def _dou_relevante(orgao: str, texto: str) -> bool:
    if any(o.lower() in orgao.lower() for o in ORGAOS_DOU):
        return tem_setor(texto) or bool(palavras_encontradas(texto))
    return bool(palavras_encontradas(texto)) and tem_setor(texto)


def coletar_dou(f: Fonte) -> tuple[list[dict], int]:
    """DOU, Seção 1. Usa o INLABS (XML oficial da Imprensa Nacional), que exige cadastro
    gratuito em https://inlabs.in.gov.br. Credenciais em INLABS_EMAIL e INLABS_SENHA
    (segredos do GitHub). Sem elas, tenta a busca pública do in.gov.br."""
    email, senha = os.environ.get("INLABS_EMAIL"), os.environ.get("INLABS_SENHA")
    if email and senha:
        return _dou_inlabs(f, email, senha)
    try:
        return _dou_busca_publica(f)
    except FalhaFonte as e:
        raise FalhaFonte(
            f"{e}. O portal in.gov.br bloqueia o servidor de coleta; configure INLABS_EMAIL e "
            "INLABS_SENHA (cadastro gratuito em inlabs.in.gov.br)"
        )


def _dou_inlabs(f: Fonte, email: str, senha: str) -> tuple[list[dict], int]:
    s = requests.Session()
    s.headers.update(HEADERS)
    r = s.post("https://inlabs.in.gov.br/logar.php", data={"email": email, "password": senha}, timeout=30)
    if not s.cookies.get("inlabs_session_cookie"):
        raise FalhaFonte(f"login no INLABS recusado (HTTP {r.status_code})")
    pubs, total, baixou = [], 0, False
    for delta in range(0, 4):                      # hoje e os 3 dias anteriores (fim de semana)
        dia = hoje() - timedelta(days=delta)
        for secao in ("DO1", "DO1E"):
            nome = f"{dia.isoformat()}-{secao}.zip"
            url = f"https://inlabs.in.gov.br/index.php?p={dia.isoformat()}&dl={nome}"
            resp = s.get(url, headers={"origem": "736372697074"}, timeout=90)
            if resp.status_code != 200 or not resp.content.startswith(b"PK"):
                continue
            baixou = True
            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                for arq in z.namelist():
                    if not arq.endswith(".xml"):
                        continue
                    try:
                        art = ET.fromstring(z.read(arq)).find(".//article")
                    except ET.ParseError:
                        continue
                    if art is None:
                        continue
                    total += 1
                    orgao = art.get("artCategory", "")
                    corpo = art.find("body")
                    ident = limpa(corpo.findtext("Identifica") or "") if corpo is not None else ""
                    ementa = limpa(corpo.findtext("Ementa") or "") if corpo is not None else ""
                    html_txt = corpo.findtext("Texto") or "" if corpo is not None else ""
                    texto = limpa(BeautifulSoup(html_txt, "html.parser").get_text(" "))
                    if not _dou_relevante(orgao, f"{ident} {ementa} {texto[:3000]}"):
                        continue
                    titulo = f"{ident or art.get('artType', 'Ato')} — {orgao.split('/')[-1]}"
                    link = art.get("pdfPage") or f"https://www.in.gov.br/web/dou/-/{art.get('name', '')}"
                    p = montar(f, titulo, link, parse_br(art.get("pubDate")), ementa or texto[:400],
                               texto=texto[:4000], tipo=art.get("artType"))
                    if p:
                        p["orgao_origem"] = orgao
                        pubs.append(p)
        if baixou and delta >= 1:
            break
    if not baixou:
        raise FalhaFonte("INLABS sem edição disponível nos últimos 4 dias")
    return pubs, total


def _dou_busca_publica(f: Fonte) -> tuple[list[dict], int]:
    pubs, total = [], 0
    for termo in ['"Agência Nacional de Energia Elétrica"', '"Agência Nacional do Petróleo"',
                  '"Ministério de Minas e Energia"', '"Amazonas"']:
        url = ("https://www.in.gov.br/consulta/-/buscar/dou?q=" + quote(termo)
               + "&s=do1&exactDate=semana&sortType=0&delta=50")
        s = sopa(url, tentativas=1)
        el = s.find("script", id=re.compile("BuscaDouPortlet_params"))
        if not el:
            raise FalhaFonte("busca do DOU sem dados")
        itens = json.loads(el.string).get("jsonArray", [])
        total += len(itens)
        for it in itens:
            texto = f"{it.get('title', '')} {it.get('content', '')}"
            orgao = it.get("hierarchyStr", "")
            if not _dou_relevante(orgao, texto):
                continue
            link = "https://www.in.gov.br/web/dou/-/" + it.get("urlTitle", "")
            p = montar(f, f"{it.get('title', '')} — {orgao.split('/')[-1]}", link,
                       parse_br(it.get("pubDate")), it.get("content", ""), texto=it.get("content", ""),
                       tipo=it.get("artType"))
            if p:
                pubs.append(p)
        time.sleep(1)
    return pubs, total


def coletar_doe_am(f: Fonte) -> tuple[list[dict], int]:
    """DOE-AM: lista as últimas edições pela API do portal, baixa o PDF da edição e
    procura, ato por ato, os que tratam dos temas da CEA."""
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise FalhaFonte("biblioteca pypdf não instalada") from e
    base = "https://diario.imprensaoficial.am.gov.br"
    lista = get(base + "/apifront/portal/edicoes/ultimas_edicoes.json").json().get("itens", [])
    if not lista:
        raise FalhaFonte("API de edições do DOE-AM sem itens")
    pubs, total = [], 0
    vistos = set()
    for ed in lista[:3]:                           # 3 edições mais recentes (inclui suplementos)
        data_ed = parse_br(ed.get("data"))
        if data_ed and (hoje() - data_ed).days > 7:
            continue
        pdf = get(f"{base}/portal/edicoes/download/{ed['id']}", timeout=120).content
        if not pdf.startswith(b"%PDF"):
            raise FalhaFonte("download da edição do DOE-AM não retornou PDF")
        leitor = PdfReader(io.BytesIO(pdf))
        texto = "\n".join((pg.extract_text() or "") for pg in leitor.pages)
        if os.environ.get("CEA_DEBUG"):
            Path("debug").mkdir(exist_ok=True)
            Path(f"debug/doeam_{ed['id']}.txt").write_text(texto, encoding="utf-8")
        atos = _dividir_atos(texto)
        total += len(atos)
        link_ed = f"{base}/portal/visualizacoes/pdf/{ed['id']}/#e:{ed['id']}"
        for cabecalho, corpo in atos:
            alvo = f"{cabecalho} {corpo[:6000]}"
            pals = [p for p in palavras_encontradas(alvo) if p["t"] != "Auto de infração"]
            if not pals and not re.search(r"ARSEPAM|CIG[AÁ]S|SEMIG|Amazonas Energia", alvo, re.I):
                continue
            chave = cabecalho[:80]
            if chave in vistos:
                continue
            vistos.add(chave)
            titulo = f"DOE-AM nº {ed.get('numero', '')} — {cabecalho[:160]}"
            p = montar(f, titulo, f"{link_ed}&ato={quote(chave[:40])}", data_ed, corpo[:500], texto=corpo[:4000])
            if p:
                pubs.append(p)
    return pubs, total


_CAB_ATO = re.compile(
    r"^\s*((?:PORTARIA|RESOLU[ÇC][ÃA]O|DECRETO|LEI(?: COMPLEMENTAR| ORDIN[ÁA]RIA)?|INSTRU[ÇC][ÃA]O NORMATIVA|"
    r"DELIBERA[ÇC][ÃA]O|EDITAL|AVISO|EXTRATO|DESPACHO|ATO|TERMO)[^\n]{0,140})$",
    re.M,
)


def _dividir_atos(texto: str) -> list[tuple[str, str]]:
    marcas = list(_CAB_ATO.finditer(texto))
    atos = []
    for i, m in enumerate(marcas):
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        cab = limpa(m.group(1))
        if not re.match(r"[A-ZÇÃÁÉÍÓÚÂÊÔ ]{4,}", cab):
            continue
        atos.append((cab, limpa(texto[m.end():fim])))
    if not atos:                                    # PDF sem cabeçalhos reconhecíveis: blocos fixos
        for i in range(0, len(texto), 3000):
            bloco = limpa(texto[i:i + 3000])
            atos.append((bloco[:120], bloco))
    return atos


def coletar_aneel(f: Fonte) -> tuple[list[dict], int]:
    """ANEEL: o portal novo (Volto) carrega as notícias por JavaScript; a API ++api++ entrega em JSON."""
    url = ("https://www.gov.br/aneel/++api++/pt-br/@search?portal_type=News%20Item&sort_on=effective"
           "&sort_order=descending&b_size=25&metadata_fields=effective&metadata_fields=description")
    dados = get(url).json()
    itens = dados.get("items", [])
    if not itens:
        raise FalhaFonte("API da ANEEL sem itens")
    pubs = []
    for it in itens[: f.limite]:
        link = it.get("@id", "")
        data = _data_iso(it.get("effective") or "")
        titulo, resumo = it.get("title", ""), it.get("description", "") or ""
        texto = ""
        if tem_setor(f"{titulo} {resumo}") or palavras_encontradas(f"{titulo} {resumo}"):
            try:
                det = get(link.replace("/aneel/pt-br/", "/aneel/++api++/pt-br/", 1), tentativas=2).json()
                texto = " ".join(b.get("plaintext", "") for b in det.get("blocks", {}).values()
                                 if isinstance(b, dict))
            except (FalhaFonte, ValueError):
                texto = ""
        p = montar(f, titulo, link, data, resumo, texto=texto)
        if p:
            pubs.append(p)
    return pubs, len(itens)


def coletar_anp_consultas(f: Fonte) -> tuple[list[dict], int]:
    """ANP: página oficial de Consultas e Audiências Públicas do ano corrente (com prazos)."""
    ano = hoje().year
    url = f"https://www.gov.br/anp/pt-br/assuntos/consultas-e-audiencias-publicas/consulta-audiencia-publica/{ano}"
    s = sopa(url)
    core = s.select_one("#content-core") or s.select_one("#content")
    if not core:
        raise FalhaFonte("estrutura da página de consultas da ANP mudou")
    links = [a for a in core.find_all("a", href=True) if re.search(r"consulta|audi[eê]ncia", a.get_text(), re.I)]
    pubs = []
    for a in links[:6]:                             # as mais recentes
        texto, data = texto_artigo(a["href"])
        m = re.search(r"Objetivos?:\s*(.{20,220}?)(?:\.\s|Programa[çc][ãa]o|$)", texto)
        assunto = m.group(1) if m else ""
        titulo = f"{a.get_text(' ', strip=True)} — {assunto}" if assunto else a.get_text(" ")
        p = montar(f, titulo, a["href"], data, texto[:500], texto=texto)
        if p:
            pubs.append(p)
        time.sleep(0.5)
    return pubs, len(links)


def coletar_arsepam_legislacao(f: Fonte) -> tuple[list[dict], int]:
    """ARSEPAM: resoluções e leis publicadas na página de Legislação (PDFs).
    A data vem da pasta de upload do WordPress (/uploads/AAAA/MM/)."""
    s = sopa("https://www.arsepam.am.gov.br/legislacao/")
    links = s.find_all("a", href=re.compile(r"\.pdf$", re.I))
    pubs = []
    for a in links:
        m = re.search(r"/uploads/(\d{4})/(\d{2})/", a["href"])
        if not m:
            continue
        data = date(int(m.group(1)), int(m.group(2)), 1)
        if (hoje() - data).days > 75:
            continue
        titulo = limpa(a.get_text(" ")) or a["href"].rsplit("/", 1)[-1]
        contexto = limpa(a.parent.get_text(" ")) if a.parent else titulo
        fonte_tmp = Fonte(f.nome, f.tema, f.url, None, exige_palavra=True, ler_artigo=False)
        p = montar(fonte_tmp, f"ARSEPAM — {contexto[:200]}", a["href"], data, contexto, texto=contexto,
                   tipo="Legislação")
        if p:
            p["data_estimada"] = True               # só sabemos o mês de publicação
            pubs.append(p)
    return pubs, len(links)


def coletar_mme_portarias(f: Fonte) -> tuple[list[dict], int]:
    """MME: portarias do ano (pasta do gov.br, ordem crescente e paginada de 20 em 20).
    Lê as duas últimas páginas (as ~40 mais recentes); entra só o que casar com as palavras-chave,
    o que descarta designações e dispensas de servidores."""
    ano = hoje().year
    base = f"https://www.gov.br/mme/pt-br/acesso-a-informacao/legislacao/portarias/{ano}"
    s = sopa(base)
    inicios = [int(m) for m in re.findall(r"b_start:int=(\d+)", str(s))]
    ultimo = max(inicios, default=0)
    vistos_pag = set()
    for _ in range(8):                                # a paginação mostra só algumas páginas por vez
        if ultimo in vistos_pag:
            break
        vistos_pag.add(ultimo)
        s_ult = sopa(f"{base}?b_start:int={ultimo}") if ultimo else s
        mais = [int(m) for m in re.findall(r"b_start:int=(\d+)", str(s_ult))]
        if max(mais, default=0) <= ultimo:
            break
        ultimo = max(mais)
    paginas = [s_ult] + ([sopa(f"{base}?b_start:int={ultimo - 20}")] if ultimo >= 20 else [])
    entradas = [e for pg in paginas for e in pg.select("article.entry")]
    if not entradas:
        raise FalhaFonte("estrutura da lista de portarias do MME mudou")
    pubs = []
    for e in entradas:
        a = e.select_one("a.url") or e.find("a", href=True)
        if not a:
            continue
        nome = limpa(a.get_text(" ")).replace("_", " ")
        desc_el = e.select_one(".description")
        desc = limpa(desc_el.get_text(" ")) if desc_el else ""
        if re.match(r"(designa|dispensa|nomeia|exonera|autoriza o afastamento|concede (licen|afast))", desc, re.I):
            continue                                  # atos de pessoal
        m = re.search(r"(\d{2}/\d{2}/\d{4})", e.get_text(" "))
        data = parse_br(m.group(1)) if m else None
        link = a["href"].removesuffix("/view")
        p = montar(f, f"MME — {nome} — {desc[:180]}", link, data, desc, texto=desc, tipo="Portaria")
        if p:
            pubs.append(p)
    return pubs, len(entradas)


def coletar_arsepam_consultas(f: Fonte) -> tuple[list[dict], int]:
    """ARSEPAM: página de Consultas Públicas Vigentes (lista de avisos/PDFs no corpo da página).
    Página sem consulta aberta devolve zero itens, o que é normal."""
    url = "https://www.arsepam.am.gov.br/consultas-publicas-vigentes/"
    s = sopa(url)
    corpo = s.select_one(".entry-content") or s.select_one("article") or s.select_one("main")
    if not corpo:
        raise FalhaFonte("estrutura da página de consultas da ARSEPAM mudou")
    links = [a for a in corpo.find_all("a", href=True)
             if not re.search(r"facebook|twitter|whatsapp|readspeaker|mailto:", a["href"], re.I)]
    pubs = []
    for a in links:
        bloco = a.find_parent(["p", "li", "div"]) or a
        contexto = limpa(bloco.get_text(" "))
        titulo = contexto if len(contexto) >= 20 else limpa(a.get_text(" "))
        m = re.search(r"/uploads/(\d{4})/(\d{2})/", a["href"])
        data = date(int(m.group(1)), int(m.group(2)), 1) if m else None
        p = montar(f, f"ARSEPAM — Consulta pública — {titulo[:180]}", urljoin(url, a["href"]), data, contexto,
                   texto=contexto, tipo="Consulta pública")
        if p:
            p["data_estimada"] = data is not None
            pubs.append(p)
    return pubs, len(links)


def coletor_lista_html(url: str, seletor_item: str, seletor_data: str | None = None, titulo_min_palavras: int = 0):
    """Páginas HTML simples (SEFAZ-AM, Agência Petrobras, ntag...)."""
    def coletar(f: Fonte) -> tuple[list[dict], int]:
        s = sopa(url)
        itens = s.select(seletor_item)
        if not itens:
            raise FalhaFonte("estrutura da página mudou (itens não encontrados)")
        pubs, vistos = [], set()
        for it in itens[: f.limite * 2]:
            a = it if it.name == "a" else it.find("a", href=True)
            if not a or not a.get("href"):
                continue
            link = urljoin(url, a["href"])
            if link in vistos or len(a.get_text(" ").split()) < titulo_min_palavras:
                continue
            vistos.add(link)
            data = None
            if seletor_data:
                el = it.select_one(seletor_data)
                if el:
                    data = parse_br(el.get("datetime") or el.get_text()) or _data_iso(el.get("datetime") or "")
            resumo_el = it.find("p")
            p = montar(f, a.get_text(" "), link, data, resumo_el.get_text(" ") if resumo_el else "")
            if p:
                pubs.append(p)
            if len(pubs) >= f.limite:
                break
        return pubs, len(itens)
    return coletar


# ════════════════════════════════════════════════════════════════════════════
# LISTA DE FONTES
# ════════════════════════════════════════════════════════════════════════════

def gn(dominio: str) -> str:
    return f"site:{dominio}"


FONTES = [
    Fonte("DOU", "Publicações Oficiais Federais", "https://www.in.gov.br", coletar_dou,
          critica=True, ler_artigo=False, limite=60),
    Fonte("DOE-AM", "Atos Oficiais Estaduais", "https://diario.imprensaoficial.am.gov.br", coletar_doe_am,
          exige_palavra=True, critica=True, ler_artigo=False, limite=40),
    Fonte("ANEEL", "Energia Elétrica", "https://www.gov.br/aneel/pt-br/assuntos/noticias", coletar_aneel,
          critica=True, ler_artigo=False, limite=20),
    Fonte("ANP", "Gás Natural / Petróleo",
          "https://www.gov.br/anp/pt-br/canais_atendimento/imprensa/noticias-comunicados",
          coletor_govbr_lista("https://www.gov.br/anp/pt-br/canais_atendimento/imprensa/noticias-comunicados"),
          critica=True, limite=15),
    Fonte("ANP — Consultas", "Consultas e Audiências Públicas",
          "https://www.gov.br/anp/pt-br/assuntos/consultas-e-audiencias-publicas", coletar_anp_consultas,
          ler_artigo=False),
    Fonte("MME", "Política Energética", "https://www.gov.br/mme/pt-br/assuntos/noticias",
          coletor_govbr_lista("https://www.gov.br/mme/pt-br/assuntos/noticias"), critica=True, limite=15),
    Fonte("IBAMA", "Licenciamento Ambiental", "https://www.gov.br/ibama/pt-br/assuntos/noticias",
          coletor_govbr_lista(f"https://www.gov.br/ibama/pt-br/assuntos/noticias/{date.today().year}"),
          exige_palavra=True, limite=20),
    Fonte("ANA", "Recursos Hídricos", "https://www.gov.br/ana/pt-br/assuntos/noticias-e-eventos/noticias",
          coletor_govbr_lista("https://www.gov.br/ana/pt-br/assuntos/noticias-e-eventos/noticias"),
          exige_palavra=True, limite=10),
    Fonte("CCEE", "Comercialização de Energia", "https://www.ccee.org.br",
          com_plano_b(coletor_lista_html(
              "https://www.ccee.org.br/busca-ccee?q=&dtIni=&dtFim=&structure=ccee-noticias&ordenacao=Mais%20recentes",
              "a[href*='/-/']"), coletor_google_news(gn("ccee.org.br"))),
          critica=True, limite=10),
    Fonte("ONS", "Operação do Sistema", "https://www.ons.org.br/paginas/imprensa/noticias",
          coletor_google_news(gn("ons.org.br")), ler_artigo=False, limite=10),
    Fonte("Petrobras", "Petróleo e Gás", "https://agencia.petrobras.com.br",
          coletor_lista_html("https://agencia.petrobras.com.br/", "a[href*='/w/']"), exige_palavra=True, limite=8),
    Fonte("TAG", "Transporte de Gás", "https://ntag.com.br",
          com_plano_b(coletor_lista_html("https://ntag.com.br/noticias/", "article"),
                      coletor_google_news(gn("ntag.com.br"))), limite=5),
    Fonte("AmE", "Energia Elétrica / AM", "https://website.ambarenergia-am.com.br",
          coletor_rss("https://website.ambarenergia-am.com.br/feed/"), limite=10),
    Fonte("Cigás", "Gás Natural / AM", "https://www.cigas.com.br",
          coletor_rss("https://www.cigas.com.br/blog-feed.xml"), critica=True, limite=10),
    Fonte("ARSEPAM", "Regulação Estadual / AM", "https://www.arsepam.am.gov.br",
          coletor_rss("https://www.arsepam.am.gov.br/feed/"), exige_palavra=True, critica=True, limite=10),
    Fonte("ARSEPAM — Legislação", "Regulação Estadual / AM", "https://www.arsepam.am.gov.br/legislacao/",
          coletar_arsepam_legislacao, exige_palavra=True, critica=True, ler_artigo=False),
    Fonte("SEMIG", "Política Energética / AM", "https://www.semig.am.gov.br",
          coletor_rss("https://www.semig.am.gov.br/feed/"), limite=10),
    Fonte("SEFAZ-AM", "Tributação / AM", "https://www.sefaz.am.gov.br/noticias",
          coletor_lista_html("https://www.sefaz.am.gov.br/noticias", "article", "time"),
          exige_palavra=True, limite=10),
    Fonte("Seinfra-AM", "Infraestrutura / AM", "https://www.seinfra.am.gov.br",
          com_plano_b(coletor_rss("https://www.seinfra.am.gov.br/feed/"), coletor_google_news(gn("seinfra.am.gov.br"))),
          exige_palavra=True, limite=8),
    # ── Seções oficiais de prazos e regras (além das notícias) ──
    Fonte("MME — Portarias", "Política Energética", "https://www.gov.br/mme/pt-br/acesso-a-informacao/legislacao/portarias",
          coletar_mme_portarias, exige_palavra=True, ler_artigo=False, limite=20),
    Fonte("EPE", "Planejamento e Leilões", "https://www.epe.gov.br/pt/imprensa/noticias",
          coletor_lista_html("https://www.epe.gov.br/pt/imprensa/noticias", "a[href*='/pt/imprensa/noticias/']",
                             titulo_min_palavras=5),
          exige_palavra=True, limite=10),
    Fonte("ONS — Consultas", "Operação do Sistema", "https://www.ons.org.br",
          coletor_google_news('site:ons.org.br ("consulta pública" OR "procedimentos de rede" OR "audiência pública")'),
          ler_artigo=False, limite=8),
    Fonte("ARSEPAM — Consultas", "Regulação Estadual / AM", "https://www.arsepam.am.gov.br/consultas-publicas-vigentes/",
          coletar_arsepam_consultas, ler_artigo=False, limite=10),
    Fonte("IPAAM", "Licenciamento Ambiental / AM", "https://www.ipaam.am.gov.br",
          coletor_rss("https://www.ipaam.am.gov.br/feed/"), exige_palavra=True, limite=10),
    Fonte("Prefeitura Manaus", "Gestão Municipal", "https://www.manaus.am.gov.br",
          coletor_rss("https://www.manaus.am.gov.br/feed/"), exige_palavra=True, limite=15),
]


# ════════════════════════════════════════════════════════════════════════════
# HISTÓRICO, ESTADO DAS FONTES E SAÍDA
# ════════════════════════════════════════════════════════════════════════════

def carregar_anterior() -> dict:
    if ARQ_SAIDA.exists():
        try:
            return json.loads(ARQ_SAIDA.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {}


def eh_registro_antigo_de_falha(p: dict) -> bool:
    t = (p.get("titulo") or "").lower()
    return "falha temporária" in t or "sem atos relevantes" in t or "verificado hoje" in t


def main():
    inicio = agora()
    print(f"\n{'=' * 60}\n  CEA Radar — coleta iniciada {inicio:%d/%m/%Y %H:%M} (Manaus)\n{'=' * 60}")
    anterior = carregar_anterior()
    estado_ant = anterior.get("fontes_status", {})

    novas: list[dict] = []
    status: dict[str, dict] = {}
    for f in FONTES:
        print(f"\n[{f.nome}]")
        ant = estado_ant.get(f.nome, {})
        try:
            pubs, vistos = f.coletor(f)
            pubs = pubs[: f.limite]
            novas.extend(pubs)
            status[f.nome] = {
                "ok": True, "url": f.url, "tema": f.tema, "critica": f.critica,
                "itens_lidos": vistos, "relevantes": len(pubs), "erro": None,
                "ultima_ok": inicio.strftime("%d/%m/%Y %H:%M"), "falhas_seguidas": 0,
                "via": "Google Notícias" if any(p.get("via") for p in pubs) else None,
            }
            print(f"  ok — {vistos} itens lidos, {len(pubs)} relevantes")
        except Exception as e:                       # noqa: BLE001 — uma fonte não derruba as outras
            msg = str(e)[:300] or type(e).__name__
            status[f.nome] = {
                "ok": False, "url": f.url, "tema": f.tema, "critica": f.critica,
                "itens_lidos": 0, "relevantes": 0, "erro": msg,
                "ultima_ok": ant.get("ultima_ok"), "falhas_seguidas": int(ant.get("falhas_seguidas", 0)) + 1,
                "via": None,
            }
            print(f"  FALHA — {msg}")

    # junta com o histórico (mesma URL = mesma publicação; mantém a 1ª coleta)
    por_id: dict[str, dict] = {}
    for p in anterior.get("publicacoes", []):
        if eh_registro_antigo_de_falha(p) or "id" not in p or p.get("regras") != REGRAS_VERSAO:
            continue
        por_id[p["id"]] = p
    for p in novas:
        if p["id"] in por_id:
            antigo = por_id[p["id"]]
            p["coletado_em"] = antigo.get("coletado_em", p["coletado_em"])
            p["notificado"] = antigo.get("notificado", False)
            if antigo.get("notificado_prazo"):
                p["notificado_prazo"] = antigo["notificado_prazo"]
        por_id[p["id"]] = p

    limite_data = hoje() - timedelta(days=DIAS_HISTORICO)
    vistos_titulo, finais = set(), []
    for p in sorted(por_id.values(), key=lambda x: (parse_br(x["data"]) or hoje()), reverse=True):
        d = parse_br(p["data"])
        if d and d < limite_data:
            continue
        chave = sem_acento(p["titulo"].lower())[:90]
        if chave in vistos_titulo:
            continue
        vistos_titulo.add(chave)
        finais.append(p)
    finais = finais[:MAX_PUBLICACOES]

    ordem = {"critico": 0, "alto": 1, "medio": 2, "baixo": 3}
    finais.sort(key=lambda p: (ordem.get(p["impacto"], 9), -(parse_br(p["data"]) or hoje()).toordinal()))

    hj = hoje()
    prazos_ativos = [p for p in finais if p.get("prazo") and parse_br(p["prazo"]) and parse_br(p["prazo"]) >= hj]
    consultas_abertas = [p for p in prazos_ativos if "consulta" in p["tags"]]
    falhas = [n for n, s in status.items() if not s["ok"]]
    por_orgao: dict[str, int] = {}
    for p in finais:
        por_orgao[p["orgao"]] = por_orgao.get(p["orgao"], 0) + 1

    fim = agora()
    saida = {
        "versao": 2,
        "ultima_coleta": fim.strftime("%d/%m/%Y %H:%M"),
        "mes_ano": ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"][fim.month - 1]
        + f"/{fim.year}",
        "total": len(finais),
        "fontes": len(FONTES),
        "fontes_ok": len(FONTES) - len(falhas),
        "fontes_com_falha": falhas,
        "fontes_status": status,
        "stats": {
            "critico": sum(p["impacto"] == "critico" for p in finais),
            "alto": sum(p["impacto"] == "alto" for p in finais),
            "medio": sum(p["impacto"] == "medio" for p in finais),
            "baixo": sum(p["impacto"] == "baixo" for p in finais),
            "consultas_abertas": len(consultas_abertas),
            "prazos_ativos": len(prazos_ativos),
            "prazos_15_dias": sum((parse_br(p["prazo"]) - hj).days <= 15 for p in prazos_ativos),
            "novas_hoje": sum(1 for p in finais if (p.get("coletado_em") or "").startswith(fim.strftime("%d/%m/%Y"))),
        },
        "por_orgao": dict(sorted(por_orgao.items(), key=lambda x: x[1], reverse=True)),
        "publicacoes": finais,
    }
    ARQ_SAIDA.parent.mkdir(exist_ok=True)
    ARQ_SAIDA.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n{'=' * 60}")
    print(f"  {len(novas)} publicações relevantes nesta coleta; {len(finais)} no histórico")
    print(f"  Prazos ativos: {len(prazos_ativos)} | Consultas abertas: {len(consultas_abertas)}")
    print(f"  Fontes ok: {len(FONTES) - len(falhas)}/{len(FONTES)}" + (f" | Falhas: {', '.join(falhas)}" if falhas else ""))
    print(f"  Duração: {(fim - inicio).seconds}s\n{'=' * 60}\n")


if __name__ == "__main__":
    main()
