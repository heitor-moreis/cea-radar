// Cloudflare Pages Function: POST /api/disparar
// Dispara o workflow scraping.yml no GitHub sem expor o token no navegador.
//
// Configure em Cloudflare Pages > Settings > Variables and Secrets:
//   GH_TOKEN    (Secret)  token "fine-grained" com acesso SÓ ao repo cea-radar, permissão Actions: Read and write
//   GH_OWNER    heitor-moreis
//   GH_REPO     cea-radar
//   GH_WORKFLOW scraping.yml
// E proteja o site inteiro (incluindo /api/*) com Cloudflare Access, liberando só e-mails da CEA.

const LIMITE_MS = 10 * 60 * 1000; // no máximo 1 disparo a cada 10 min (por instância)
let ultimoDisparo = 0;

export async function onRequestPost({ request, env }) {
  // Cloudflare Access coloca este cabeçalho depois de autenticar o usuário.
  const email = request.headers.get('Cf-Access-Authenticated-User-Email');
  if (!email || !email.toLowerCase().endsWith('@cea-termoeletrica.com.br')) {
    return new Response('Não autorizado', { status: 401 });
  }
  // Só aceita chamadas vindas do próprio site.
  const origin = request.headers.get('Origin');
  if (origin && origin !== new URL(request.url).origin) {
    return new Response('Origem inválida', { status: 403 });
  }
  if (Date.now() - ultimoDisparo < LIMITE_MS) {
    return new Response('Aguarde alguns minutos antes de disparar de novo', { status: 429 });
  }

  const resp = await fetch(
    `https://api.github.com/repos/${env.GH_OWNER}/${env.GH_REPO}/actions/workflows/${env.GH_WORKFLOW}/dispatches`,
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: 'application/vnd.github+json',
        'User-Agent': 'cea-radar',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ ref: 'main' }),
    }
  );
  if (resp.status !== 204) {
    return new Response('Falha ao disparar a coleta', { status: 502 });
  }
  ultimoDisparo = Date.now();
  console.log(`Coleta disparada por ${email}`);
  return new Response(null, { status: 204 });
}
