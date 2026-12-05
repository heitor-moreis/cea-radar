# CEA Radar — guia para desenvolvedores

Este documento explica o que acontece em cada etapa do sistema e onde fica cada coisa.
Leia antes de alterar o código. Detalhes de fontes e critérios estão em [COLETA.md](COLETA.md);
hospedagem e segurança em [SEGURANCA.md](SEGURANCA.md).

## Visão geral

O sistema tem três etapas. Elas só se comunicam por um arquivo: `data/publicacoes.json`.

```
 ┌──────────────────────┐     ┌────────────────────────┐     ┌──────────────────────────┐
 │ 1. COLETA            │     │ 2. CLASSIFICAÇÃO       │     │ 3. PAINEL                │
 │ scraper.py           │ ──▶ │ scraper.py +           │ ──▶ │ index.html               │
 │ (GitHub Actions,     │     │ config/palavras_chave  │     │ css/style.css            │
 │  3x por dia)         │     │ .json                  │     │ js/app.js                │
 └──────────────────────┘     └───────────┬────────────┘     └──────────────────────────┘
                                          │ grava
                                          ▼
                               data/publicacoes.json  ──▶ tools/alertas.py (e-mail)
                                                      ──▶ tools/verificar_saude.py
```

- A coleta e a classificação rodam no servidor do GitHub (Python). O navegador nunca acessa as fontes.
- O painel é um site estático: HTML, CSS e JavaScript puros, sem build e sem framework.
  Ele só lê `data/publicacoes.json` e desenha as telas.

## Mapa de arquivos

| Arquivo | Etapa | O que faz |
|---|---|---|
| `.github/workflows/scraping.yml` | Coleta | Agenda e executa a coleta (dias úteis, 07h17 de Manaus, para os dados estarem prontos às 8h), envia alertas, salva o JSON e roda o teste de saúde. |
| `scraper.py` | Coleta + classificação | Lê cada fonte, filtra o que importa para a CEA, extrai prazos e define o impacto. |
| `config/palavras_chave.json` | Classificação | Lista única de palavras-chave, usada pelo scraper e pela tela "Temas". |
| `data/publicacoes.json` | Saída | Publicações, estado de cada fonte e data da última coleta. Gerado automaticamente: não edite à mão. |
| `tools/alertas.py` | Pós-coleta | E-mail (Resend) com publicações críticas novas e prazos em até 15 dias. |
| `tools/relatorios.py` | Pós-coleta | Lê boletins e dados oficiais (ANEEL, ONS, MME, ANP, EPE, CCEE) e grava `data/relatorios.json` para a aba Relatórios. Não gera alertas. |
| `tools/verificar_saude.py` | Pós-coleta | Falha o workflow se uma fonte crítica ficar 3 coletas seguidas fora do ar. |
| `index.html` | Painel | Estrutura das telas (só HTML). Cada tela é um `<div class="page" id="pg-...">`. |
| `css/style.css` | Painel | Todo o visual, dividido em 23 seções numeradas (índice no topo do arquivo). |
| `js/app.js` | Painel | Toda a lógica do navegador, dividida em 22 seções numeradas (índice no topo do arquivo). |
| `assets/logo-cea.jpg` | Painel | Logo usado no login e na barra lateral. |
| `functions/api/disparar.js` | Painel (opcional) | Função do Cloudflare Pages que dispara a coleta sem expor o token do GitHub. |
| `_headers` | Hospedagem | Cabeçalhos de segurança (lidos pelo Cloudflare Pages; o GitHub Pages ignora). |

## Etapa 1 — Coleta (`scraper.py`)

1. `main()` carrega o JSON anterior (`carregar_anterior()`) para não perder o histórico.
2. Percorre a lista `FONTES`. Cada fonte tem um coletor: RSS (`coletor_rss`), páginas gov.br
   (`coletor_govbr_lista`), Google Notícias (`coletor_google_news`) ou um coletor próprio
   (`coletar_dou`, `coletar_doe_am`, `coletar_aneel`...). `com_plano_b()` tenta uma segunda forma
   quando a primeira falha.
3. Cada item encontrado passa por `montar()`, que chama a classificação (etapa 2).
4. Junta o resultado com o histórico, remove duplicados, descarta o que passou de `DIAS_HISTORICO`
   (120 dias) e grava `data/publicacoes.json` com `ultima_coleta`, `fontes_status` e `publicacoes`.

**Para adicionar uma fonte:** acrescente um item em `FONTES` com o coletor adequado, rode
`python scraper.py` localmente e confira o `fontes_status` da nova fonte no JSON.

## Etapa 2 — Classificação (`scraper.py` + `config/palavras_chave.json`)

1. `palavras_encontradas()` procura as palavras-chave do JSON de configuração (sem diferenciar acentos).
2. `relevancia()` decide se o item interessa à CEA (setor de energia/gás, menção direta, Amazonas).
3. `extrair_prazo()` procura datas reais de prazo no texto. Sem data no texto, não há prazo.
4. `classificar()` define o impacto (`critico`, `alto`, `medio`, `baixo`) e o campo `motivo`,
   que o painel mostra ao usuário.
5. `gerar_tags()` cria as etiquetas usadas nos filtros (`consulta`, `gas`, `energia`...).

**Ao mudar regras de classificação,** aumente `REGRAS_VERSAO` no topo do `scraper.py`: o
histórico é reclassificado na próxima coleta.

**Para mudar palavras-chave,** edite só `config/palavras_chave.json`. O scraper e o painel leem
o mesmo arquivo.

### Formato de uma publicação no JSON

```json
{
  "titulo": "...", "orgao": "ANEEL", "data": "04/12/2026", "url": "https://...",
  "impacto": "alto", "motivo": "por que recebeu esse impacto",
  "tags": ["consulta", "energia"], "prazo": "18/12/2026", "prazo_trecho": "trecho do texto oficial"
}
```

Se mudar esse formato, ajuste também `js/app.js` (seções 4, 12, 13 e 16) e `tools/alertas.py`.

## Etapa 3 — Painel (`index.html`, `css/style.css`, `js/app.js`)

Ordem de carregamento no navegador:

1. `index.html` carrega as fontes do Google, o Chart.js (cdnjs) e `css/style.css` no `<head>`.
2. No fim do `<body>`, carrega `js/app.js`, que já encontra todos os elementos da página.
3. `carregarPublicacoes()` (seção 4 do `app.js`) baixa `data/publicacoes.json` e chama cada
   renderizador: Dashboard, prazos, notificações, KPIs, tabela, relatórios, fontes e palavras-chave.
   Cada um roda separado: se um falhar, os outros continuam.
4. `renderCharts()` (seção 18b) desenha os gráficos quando a página termina de carregar.

Navegação: `navTo('db')`, `navTo('pub')` etc. mostram a tela `pg-db`, `pg-pub`... e escondem as outras.

O que ainda é só local (fica no navegador de cada pessoa): login, prazos concluídos
(`localStorage`), palavras-chave adicionadas pela tela e as telas Usuários/Configurações.
Quando houver backend, esses pontos estão marcados nos comentários do `app.js`.

## Regras de segurança

- Nada de token, senha ou chave em `index.html`, `css/` ou `js/`: tudo isso é público.
  Segredos ficam em GitHub → Settings → Secrets (coleta) ou nas variáveis do Cloudflare (`functions/`).
- Texto vindo de fontes externas entra no HTML só por `esc()`. Argumentos de `onclick` usam
  `jsArg()` e links usam `safeUrl()` (seção 1 do `app.js`).
- A política de segurança (CSP) está na `<meta http-equiv="Content-Security-Policy">` do
  `index.html`. Ela libera só o próprio site, `cdnjs.cloudflare.com` (Chart.js) e as fontes do
  Google. Ao incluir outra biblioteca externa, acrescente o domínio ali, senão o navegador bloqueia.
- A CSP ainda precisa de `'unsafe-inline'` em `script-src` porque o HTML usa `onclick="..."`.
  Próximo passo para endurecer: trocar esses atributos por `addEventListener` no `app.js` e tirar
  `'unsafe-inline'`.

## Rodar localmente

```bash
pip install -r requirements.txt
python scraper.py               # atualiza data/publicacoes.json
python -m http.server 8000      # abra http://localhost:8000
```

Abrir o `index.html` direto do disco (`file://`) não funciona: o navegador bloqueia a leitura do JSON.
