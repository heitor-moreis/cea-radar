# CEA Radar

Radar regulatório da CEA: coleta automática de publicações de órgãos do setor de energia e gás, com painel de prazos e impactos.

## Estrutura

```
index.html                 estrutura das telas do painel (HTML)
css/style.css              visual do painel
js/app.js                  lógica do painel no navegador
assets/logo-cea.jpg        logo
data/publicacoes.json      dados gerados pela coleta (não editar à mão)
config/palavras_chave.json palavras-chave usadas pela coleta e pelo painel
scraper.py                 coleta e classificação (roda no GitHub Actions)
tools/                     alertas por e-mail e teste de saúde das fontes
functions/api/             disparo manual da coleta (Cloudflare Pages)
.github/workflows/         agendamento da coleta
```

## Documentação

- Como o sistema funciona, etapa por etapa, e onde mexer: [ARQUITETURA.md](ARQUITETURA.md)
- Fontes, prazos, critérios de impacto e configuração da coleta: [COLETA.md](COLETA.md)
- Segurança e hospedagem: [SEGURANCA.md](SEGURANCA.md)
