# CEA Radar — Correções de segurança e limpeza do histórico do git

Arquivos desta pasta (os originais na raiz de `/mnt/project-files` não foram alterados):

| Arquivo | O que é |
|---|---|
| `index.html` | Versão corrigida de `index (4).html`. Substitui o `index.html` do repositório. |
| `functions/api/disparar.js` | Backend pequeno que dispara a coleta guardando o token no servidor (Cloudflare Pages). Opcional: sem ele, o botão "Atualizar dados" fica desativado e a coleta automática continua. |
| `_headers` | Cabeçalhos de segurança para o Cloudflare Pages (copiar para a raiz do repo). |
| `LEIA-ME-seguranca.md` | Este guia. |

---

## 1. O que mudou no `index.html`

1. **Token do GitHub removido.** A constante `GH_TOKEN` não existe mais. O botão "Atualizar dados" agora chama `SCRAPE_ENDPOINT` (vazio por padrão). Vazio = mostra "disparo manual desativado" na hora, sem a espera falsa de 3 minutos.
2. **Senhas removidas.** Sumiram a lista `USERS` (Fernando Melo / `analista@cea.com.br`) e o e-mail e a senha pré-preenchidos no formulário. O login agora aceita qualquer e-mail `@cea-termoeletrica.com.br` com senha não vazia, e monta o nome a partir do e-mail (ex.: `joao.silva@` vira "Joao Silva").
   **Importante:** essa tela continua sem proteger nada, como antes. A proteção real tem que vir de fora da página (passo 4).
3. **Proteção contra XSS.** Foram criadas três funções:
   - `esc()` escapa `& < > " ' \`` antes de inserir texto via `innerHTML`. Ela foi aplicada a todos os campos que vêm do scraper ou do usuário (título, órgão, tema, data, descrição, prazo, palavras-chave, prazos concluídos, fontes, alertas): cerca de 70 pontos.
   - `jsArg()` protege os valores usados dentro de `onclick="..."` (concluir prazo, remover palavra-chave, filtrar órgão, remover concluído).
   - `safeUrl()` só aceita links `http://` ou `https://`. Um link `javascript:` vindo de um site raspado vira "fonte indisponível".
4. **Content-Security-Policy** no `<head>`: só carrega scripts do próprio site e do cdnjs, fontes do Google, e só faz requisições ao próprio domínio. Também bloqueia plugins (`object-src`) e troca de `<base>`.

**Como testei:** abri as duas versões num Chrome sem interface com um `publicacoes.json` malicioso (título com `<img onerror=...>`, órgão com `<svg onload=...>`, link `javascript:`).
- A versão original executou o script injetado e manteve o link `javascript:`.
- A versão corrigida mostrou tudo como texto, bloqueou o link e não teve erros no console.

O login com e-mail da CEA funcionou, o com `@gmail.com` foi recusado, e os campos abriram vazios.

---

## 2. Antes de tudo: revogar o token (5 minutos, hoje)

O token `ghp_sL63…` está público há meses. Apagar do código **não** desativa o token; só a revogação desativa.

1. GitHub → foto de perfil → **Settings** → **Developer settings** → **Personal access tokens** → **Tokens (classic)**.
2. Encontre o token usado no CEA Radar e clique em **Delete**. Na dúvida, apague todos os que não reconhece.
3. Em **Settings → Security log**, procure ações estranhas desde a criação do token (pushes, repositórios novos, mudanças de configuração).
4. Se a senha `fernandomelo01` for usada em qualquer sistema real da CEA, peça ao Fernando para trocá-la.

---

## 3. Limpar o histórico do git

Depois do commit do novo `index.html`, o token e as senhas continuam em todos os commits antigos. Você tem dois caminhos.

### Caminho A (recomendado, mais simples): repositório novo e limpo

1. No seu computador, baixe o repositório atual:
   ```bash
   git clone https://github.com/heitor-moreis/cea-radar.git cea-radar-antigo
   ```
2. Crie uma pasta nova só com os arquivos atuais, sem a pasta `.git`:
   ```bash
   mkdir cea-radar-limpo
   rsync -a --exclude .git cea-radar-antigo/ cea-radar-limpo/
   cp CAMINHO/seguranca/index.html cea-radar-limpo/index.html
   mkdir -p cea-radar-limpo/functions/api
   cp CAMINHO/seguranca/functions/api/disparar.js cea-radar-limpo/functions/api/
   ```
   (No Windows, copie as pastas pelo Explorador e apague a pasta oculta `.git` da cópia.)
3. Confira que não sobrou nada sensível:
   ```bash
   cd cea-radar-limpo
   grep -rnE "ghp_|github_pat_|fernandomelo01|'password'" . || echo "limpo"
   ```
4. No GitHub, apague o repositório antigo (**Settings → General → Danger Zone → Delete this repository**). Depois crie um novo com o mesmo nome, **privado**.
5. Suba o conteúdo:
   ```bash
   git init -b main
   git add .
   git commit -m "CEA Radar — versão limpa"
   git remote add origin https://github.com/heitor-moreis/cea-radar.git
   git push -u origin main
   ```
6. Recrie os segredos do repositório (se houver) em **Settings → Secrets and variables → Actions**.

Com isso você perde o histórico de commits, o que para este projeto não faz falta.

### Caminho B: reescrever o histórico mantendo os commits

1. Instale o git-filter-repo: `pip install git-filter-repo`.
2. Clone um espelho:
   ```bash
   git clone --mirror https://github.com/heitor-moreis/cea-radar.git
   cd cea-radar.git
   ```
3. Crie o arquivo `../substituir.txt` com o conteúdo abaixo. Na primeira linha, troque `TOKEN_COMPLETO` pelo token inteiro que estava no código (`ghp_sL63…`):
   ```
   TOKEN_COMPLETO==>REMOVIDO
   fernandomelo01==>REMOVIDO
   regex:pass:'password'==>pass:'REMOVIDO'
   ```
4. Rode:
   ```bash
   git filter-repo --replace-text ../substituir.txt
   git log -p --all | grep -E "ghp_|fernandomelo01" || echo "limpo"
   ```
5. Reenvie (o filter-repo remove o `origin`, por isso é preciso adicioná-lo de novo):
   ```bash
   git remote add origin https://github.com/heitor-moreis/cea-radar.git
   git push --force --all
   git push --force --tags
   ```
6. Torne o repositório **privado**.

**Limites dos dois caminhos:** forks, clones feitos por terceiros e o cache do GitHub podem guardar cópias antigas. Por isso a revogação do passo 2 é o que realmente resolve. Se quiser, peça ao suporte do GitHub (support.github.com) para limpar as "cached views".

Depois de limpar, ative em **Settings → Code security**: **Secret scanning** e **Push protection**. Assim o GitHub bloqueia um push que contenha token.

---

## 4. Proteger o site de verdade (o login da página não protege)

Repositório privado e GitHub Pages juntos exigem plano pago do GitHub. Em vez disso:

1. **Cloudflare Pages:** crie um projeto conectado ao repositório privado. Não precisa de build: o diretório de saída é a raiz.
2. **Cloudflare Zero Trust → Access → Applications:** crie uma aplicação para o domínio do site, com a política "Emails ending in `@cea-termoeletrica.com.br`". Quem não for da CEA nem chega a ver o HTML ou o `data/publicacoes.json`.
3. **(Opcional) Botão "Atualizar dados":**
   - Crie um token **fine-grained** no GitHub com acesso só ao repositório `cea-radar` e permissão **Actions: Read and write**.
   - Em Cloudflare Pages → **Settings → Variables and Secrets**, cadastre:
     - `GH_TOKEN` (como Secret)
     - `GH_OWNER = heitor-moreis`
     - `GH_REPO = cea-radar`
     - `GH_WORKFLOW = scraping.yml`
     - `ACCESS_TEAM` = domínio da equipe no Zero Trust (ex.: `cea-radar.cloudflareaccess.com`)
     - `ACCESS_AUD` = "Application Audience (AUD) Tag" da aplicação no Access
   - No `js/app.js` (seção 1), troque `const SCRAPE_ENDPOINT = '';` por `const SCRAPE_ENDPOINT = '/api/disparar';`.
   - A função confere a assinatura do JWT do Access (`Cf-Access-Jwt-Assertion`), exige o cabeçalho `Origin` do próprio site, limita a um disparo a cada 10 minutos e registra cada tentativa nos logs da função (Cloudflare Pages → Functions → Real-time logs). Sem `ACCESS_TEAM` e `ACCESS_AUD`, recusa tudo.
4. Pode apagar o `.github/workflows/disparo.yml`: o botão usa o `scraping.yml`, e ninguém chama o `disparo.yml`.
5. Desative o GitHub Pages do repositório antigo (**Settings → Pages**) para o site antigo sair do ar.

## 5. O que ainda fica para depois (fora desta correção)

- A tela **Usuários** e **Configurações** ainda mostram o nome e o e-mail do Fernando fixos no HTML. Isso não é segredo, mas é dado pessoal (LGPD). Troque por dados vindos do login quando houver Supabase.
- A CSP ainda precisa de `'unsafe-inline'` porque o HTML usa muitos `onclick`. O JavaScript já está separado em `js/app.js`; trocar os `onclick` por `addEventListener` permite tirar o `'unsafe-inline'`.
- Headers como `X-Frame-Options` e `Strict-Transport-Security` não funcionam via `<meta>`. No Cloudflare Pages, crie um arquivo `_headers` na raiz:
  ```
  /*
    X-Frame-Options: DENY
    X-Content-Type-Options: nosniff
    Referrer-Policy: strict-origin-when-cross-origin
    Strict-Transport-Security: max-age=31536000
  ```
- O comentário do cron em `scraping.yml` diz Manaus UTC-3, mas Manaus é UTC-4. A coleta roda às 07:00 de Manaus, não às 08:00. Para 08:00, use `0 12 * * 1-5`.
