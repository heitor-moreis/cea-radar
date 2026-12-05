# CEA Radar — como a coleta funciona

## Resumo

- `scraper.py` roda no GitHub Actions uma vez por dia, de segunda a sexta (07h17 de Manaus, para os dados estarem prontos às 8h) e grava `data/publicacoes.json`.
- O painel (`index.html`) lê esse arquivo. Nada no painel é inventado: prazos, KPIs e o estado das fontes vêm do arquivo.
- As palavras-chave ficam em `config/palavras_chave.json` (71 termos em 7 categorias, incluindo **Segurança**). O scraper e a tela "Temas & Palavras-chave" usam a mesma lista.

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
| MME — Portarias | Pasta oficial de portarias do ano (duas últimas páginas) | Só com palavra-chave; atos de pessoal (designa, dispensa, nomeia) são descartados. |
| EPE | Lista de notícias da EPE | Só com palavra-chave (leilões, cadastramento, PDE). |
| ONS — Consultas | Google Notícias restrito a ons.org.br (consultas, Procedimentos de Rede) | O site do ONS carrega por JavaScript. |
| ARSEPAM — Consultas | Página "Consultas Públicas Vigentes" | Sem consulta aberta, a fonte fica com zero itens (normal). |
| IPAAM | Feed RSS oficial | Só com palavra-chave (licenciamento, licenças, condicionantes). |

Seções que **não** dá para ler a partir do GitHub: a lista oficial de consultas/audiências e as pautas da Diretoria da ANEEL (antigo.aneel.gov.br e www2.aneel.gov.br respondem HTTP 403 ao servidor do GitHub) e o sistema de consultas do MME (aplicação em JavaScript). As consultas da ANEEL e do MME continuam chegando pelas notícias oficiais de cada órgão, e o calendário das reuniões da ANEEL aparece na aba Relatórios.

## Relatórios oficiais (aba Relatórios)

`tools/relatorios.py` roda depois da coleta e grava `data/relatorios.json`: calendário das reuniões públicas da ANEEL (com a próxima data), Agenda Regulatória da ANEEL e da ANP, CMO semanal do ONS (valor do Norte), CVU e geração térmica do ONS (dados abertos), boletim de gás natural do MME, mercado de gás da ANP, PDE e boletim de mercado da EPE e PLD da CCEE (só link: o site bloqueia leitura automática). Não gera alertas.

## Prazos

O scraper só grava um prazo quando a data aparece no texto oficial ao lado de palavras como "prazo", "contribuições", "inscrições", "até", "período", "encerra", "audiência pública". Em intervalos ("07/12/2026 a 21/12/2026") vale a data final; em prorrogações vale a data nova. "Prazo de 45 dias" sem data vira prazo **calculado** (marcado assim no painel). O trecho do texto que originou o prazo aparece no painel.

## Impacto (critérios do painel, regras versão 4)

Cada publicação responde a três perguntas, e o motivo do nível é gravado no campo `motivo` (aparece no painel e no e-mail):

1. **É da atuação da CEA?** Sim quando cita a CEA ou o entorno (Cigás, Urucu/Coari, sistema isolado, Amazonas Energia) ou quando bate palavras-chave das categorias Gás Natural, Energia Elétrica, Tributação, Licenciamento Ambiental ou Segurança. Revenda de combustíveis, upstream de petróleo (blocos, queima, conteúdo local, oferta permanente), biocombustíveis, GLP, transporte de passageiros e programas sociais ficam fora.
2. **Qual a natureza?** Consulta/audiência pública, regra nova ou alterada (resolução, decreto, lei, portaria, "estabelece", "altera", "entra em vigor"), tarifa, leilão com inscrição aberta, notícia ou notícia institucional.
3. **Tem prazo real?** Data no texto oficial (contribuições, adequação, período de transição, vigência).

- **Crítico**: da atuação da CEA + consulta, regra, tarifa ou leilão + prazo ativo.
- **Alto**: da atuação da CEA + regra, consulta ou tarifa sem prazo no texto (avaliar internamente; vale até 45 dias da publicação); ou publicação que cita a CEA/entorno com prazo ativo.
- **Médio**: notícia do setor sem ação; consulta/regra com prazo encerrado; consulta ou regra de outro segmento que ainda tem prazo; agenda regulatória com prazo.
- **Baixo**: notícia institucional (eventos, prêmios, simulados, visitas), ato individual de outra empresa (ex.: incentivo fiscal concedido a terceiro), tarifa de distribuidora de outro estado, assunto fora do setor.
- O e-mail de prazos só inclui publicações Crítico ou Alto.

Para ajustar: `classificar()` e as listas `R_*` em `scraper.py`. Ao mudar, suba `REGRAS_VERSAO` para o histórico ser refeito.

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
