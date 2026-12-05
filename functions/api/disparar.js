// Cloudflare Pages Function: POST /api/disparar
// Dispara o workflow scraping.yml no GitHub sem expor o token no navegador.
//
// Configure em Cloudflare Pages > Settings > Variables and Secrets:
//   GH_TOKEN     (Secret)  token "fine-grained" com acesso SÓ ao repo, permissão Actions: Read and write
//   GH_OWNER     dono do repositório
//   GH_REPO      nome do repositório
//   GH_WORKFLOW  scraping.yml
//   ACCESS_TEAM  domínio da equipe no Cloudflare Zero Trust (ex.: cea-radar.cloudflareaccess.com)
//   ACCESS_AUD   "Application Audience (AUD) Tag" da aplicação no Cloudflare Access
// E proteja o site inteiro (incluindo /api/*) com Cloudflare Access, liberando só e-mails da CEA.
// Sem ACCESS_TEAM e ACCESS_AUD a função recusa tudo (falha fechada).

const DOMINIO = '@cea-termoeletrica.com.br';
const LIMITE_MS = 10 * 60 * 1000; // no máximo 1 disparo a cada 10 min (por instância; ver plano de ação)
let ultimoDisparo = 0;

const b64url = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
const json = (s) => JSON.parse(new TextDecoder().decode(b64url(s)));

// Confere o JWT que o Cloudflare Access envia em Cf-Access-Jwt-Assertion:
// assinatura RS256 com as chaves públicas da equipe, audiência, emissor e validade.
async function validarAccess(request, env) {
  if (!env.ACCESS_TEAM || !env.ACCESS_AUD) return null;
  const token = request.headers.get('Cf-Access-Jwt-Assertion');
  if (!token) return null;
  const partes = token.split('.');
  if (partes.length !== 3) return null;
  let header, payload;
  try { header = json(partes[0]); payload = json(partes[1]); } catch { return null; }
  if (header.alg !== 'RS256') return null;

  const issuer = `https://${env.ACCESS_TEAM}`;
  const certs = await fetch(`${issuer}/cdn-cgi/access/certs`, { cf: { cacheTtl: 3600 } }).then((r) => r.json());
  const jwk = (certs.keys || []).find((k) => k.kid === header.kid);
  if (!jwk) return null;
  const chave = await crypto.subtle.importKey('jwk', jwk, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
  const ok = await crypto.subtle.verify(
    'RSASSA-PKCS1-v1_5', chave, b64url(partes[2]), new TextEncoder().encode(`${partes[0]}.${partes[1]}`)
  );
  if (!ok) return null;

  const agora = Math.floor(Date.now() / 1000);
  const aud = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
  if (!aud.includes(env.ACCESS_AUD) || payload.iss !== issuer || !(payload.exp > agora)) return null;
  const email = String(payload.email || '').toLowerCase();
  return email.endsWith(DOMINIO) ? email : null;
}

export async function onRequestPost({ request, env }) {
  const ip = request.headers.get('CF-Connecting-IP') || '?';

  // Só aceita chamadas vindas do próprio site (Origin obrigatório).
  const origin = request.headers.get('Origin');
  if (!origin || origin !== new URL(request.url).origin) {
    console.warn(JSON.stringify({ evento: 'disparo_recusado', motivo: 'origem', origin, ip }));
    return new Response('Origem inválida', { status: 403 });
  }

  const email = await validarAccess(request, env).catch(() => null);
  if (!email) {
    console.warn(JSON.stringify({ evento: 'disparo_recusado', motivo: 'nao_autenticado', ip }));
    return new Response('Não autorizado', { status: 401 });
  }

  if (Date.now() - ultimoDisparo < LIMITE_MS) {
    console.warn(JSON.stringify({ evento: 'disparo_recusado', motivo: 'limite', email, ip }));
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
    console.error(JSON.stringify({ evento: 'disparo_falhou', status: resp.status, email, ip }));
    return new Response('Falha ao disparar a coleta', { status: 502 });
  }
  ultimoDisparo = Date.now();
  console.log(JSON.stringify({ evento: 'disparo_ok', email, ip, em: new Date().toISOString() }));
  return new Response(null, { status: 204 });
}

