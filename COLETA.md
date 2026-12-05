# CEA Radar — como a coleta funciona

## Resumo

- `scraper.py` roda no GitHub Actions 3 vezes por dia, todos os dias (06h, 11h e 17h de Manaus) e grava `data/publicacoes.json`.
- O painel (`index.html`) lê esse arquivo. Nada no painel é inventado: prazos, KPIs e o estado das fontes vêm do arquivo.
- As palavras-chave ficam em `config/palavras_chave.json` (69 termos em 7 categorias, incluindo **Segurança**). O scraper e a tela "Temas & Palavras-chave" usam a mesma lista.

## Fontes e como cada uma é lida

| Fonte | Como é lida | Observação |
| --- | --- | --- |
| DOU (Seção 1 e extra) | INLABS, XML oficial da Imprensa Nacional | **Precisa de cadastro gratuito** (ver abaixo). O portal in.gov.br bloqueia o servidor do GitHub. |
| DOE-AM | API de edições do portal + PDF da edição, ato por ato | Só entram atos com palavra-chave ou que citam ARSEPAM, Cigás, SEMIG, Amazonas Energia. |
| ANEEL | API JSON do portal gov.br (Volto) + texto de cada notícia | A página de notícias carrega por JavaScript; a API não. |
| ANP | Lista de notícias + página oficial de Consultas e Audiências Públicas do ano | As páginas de consulta trazem o período de contribuição. |
| MME, IBAMA, ANA | Lista de notícias gov.br | IBAMA e ANA só entram com palavra-chave. |
| CCEE | Página de notícias; plano B: Google Notícias restrito a ccee.org.br | A CCEE bloqueia o servidor do GitHub (HTTP 403). |
| ONS | Google Notícias restrito a ons.org.br | A página do ONS carrega por JavaScript. |
| TAG | ntag.com.br; plano B: Google Notícias | O domínio antigo tag.com.br não existe mais. |
| Petrobras | Agência Petrobras | Só com palavra-chave. |
| AmE (Âmbar Energia), Cigás, ARSEPAM, SEMIG, Prefeitura de Manaus | Feed RSS oficial (data real de publicação) | ARSEPAM e Prefeitura só com palavra-chave. |
| ARSEPAM — Legislação | PDFs da página de Legislação (resoluções novas) | A data é o mês da pasta de upload. |
| SEFAZ-AM, Seinfra-AM | Lista HTML / RSS; Seinfra com plano B | Só com palavra-chave. |

## Prazos

O scraper só grava um prazo quando a data aparece no texto oficial ao lado de palavras como "prazo", "contribuições", "inscrições", "até", "período", "encerra", "audiência pública". Em intervalos ("07/12/2026 a 21/12/2026") vale a data final; em prorrogações vale a data nova. "Prazo de 45 dias" sem data vira prazo **calculado** (marcado assim no painel). O trecho do texto que originou o prazo aparece no painel.

## Impacto (critérios do painel)

- **Crítico**: título fala de consulta/audiência pública, minuta ou proposta de resolução, revisão ou reajuste tarifário, e o prazo está ativo (ou a publicação tem até 30 dias e não informa prazo).
- **Alto**: tomada de subsídios, nota técnica, resolução, lei, decreto, leilão, outorga, autorização, auto de infração, multa; ou qualquer publicação com prazo ativo.
- **Médio**: portaria, despacho, comunicado, decisão, edital, agenda regulatória.
- **Baixo**: informativo.
- Sobe um nível quando cita diretamente a CEA, Cigás, ARSEPAM, sistema isolado, Urucu/Coari, ou quando um órgão federal fala do Amazonas/Manaus.

## O que o administrador precisa configurar (GitHub → Settings → Secrets and variables → Actions)

| Segredo | Para quê | Obrigatório? |
| --- | --- | --- |
| `INLABS_EMAIL`, `INLABS_SENHA` | Ler o DOU. Cadastro gratuito em https://inlabs.in.gov.br | **Sim**, sem isso o DOU fica fora |
| `RESEND_API_KEY` | Enviar e-mails de alerta (https://resend.com, plano gratuito) | Para ter alertas por e-mail |
| `ALERTA_EMAILS` | Destinatários, separados por vírgula | Para ter alertas por e-mail |
| `ALERTA_REMETENTE` | Remetente com domínio verificado no Resend (ex.: `CEA Radar <radar@dominio.com.br>`) | Para enviar a qualquer destinatário |
| Variável `SITE_URL` | Link do painel no e-mail | Opcional |

## Avisos automáticos

- **Faixa no Dashboard** quando alguma fonte falhou na última coleta (vermelha se for fonte essencial).
- **Teste de saúde**: se uma fonte essencial falhar 3 coletas seguidas, o workflow termina com erro e o GitHub manda e-mail ao dono do repositório.
- **E-mail de alertas** (se configurado): novas publicações críticas e prazos que vencem em até 15 dias, sem repetir o mesmo aviso.

## Manutenção

- Ao mudar filtros ou classificação no `scraper.py`, aumente `REGRAS_VERSAO`: o histórico é refeito na próxima coleta.
- Para incluir uma palavra-chave, edite `config/palavras_chave.json` (o painel e o scraper passam a usar na hora).
- Sites mudam de layout. Quando uma fonte começar a falhar, o teste de saúde avisa; a mensagem de erro aparece em "Fontes Monitoradas".
