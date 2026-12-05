/* ==========================================================================
   CEA Radar Regulatório — lógica do painel (js/app.js)
   --------------------------------------------------------------------------
   Este arquivo roda no navegador. Ele NÃO coleta nada: a coleta é feita pelo
   scraper.py (GitHub Actions), que grava data/publicacoes.json. Aqui o painel
   só lê esse JSON e desenha as telas.

   Fluxo ao abrir a página:
     1. Tela de login (seção 2) pede e-mail corporativo.
     2. carregarPublicacoes() (seção 4) baixa data/publicacoes.json e chama
        os renderizadores: Dashboard, Prazos, Notificações, KPIs,
        Publicações, Relatórios, Fontes e Palavras-chave.
     3. renderCharts() (seção 18) desenha os gráficos com Chart.js quando a
        página termina de carregar.

   Formato de cada publicação (vem do scraper, não altere só aqui):
     { titulo, orgao, data, url, impacto: critico|alto|medio|baixo,
       tags: [...], prazo: "dd/mm/aaaa" ou null, prazo_trecho, motivo, ... }

   Índice (procure pelos números):
     1. Segurança e botão "Atualizar dados"
     2. Login (apenas visual)
     3. Animação do fundo do login
     4. Dados: carregamento do JSON, Dashboard, prazos, KPIs
     5. Listas fixas (alertas, fontes, palavras-chave padrão)
     6. Navegação entre páginas
     7. Modo escuro
     8. Notificações
     9. Menu no celular
    10. Popup de impacto
    11. Concluir prazos (salvo no navegador)
    12. Tabela de publicações
    13. Detalhe da publicação
    14. Alertas
    15. Fontes (cards fixos)
    16. Temas e palavras-chave + Relatórios
    17. Prazos concluídos e Fontes monitoradas
    18. Busca e gráficos
    19. Filtro por órgão
    20. Exportar CSV
    21. Popup do gráfico de barras
    22. Início

   Regras de segurança para quem for mexer:
     - Nunca coloque token, senha ou chave neste arquivo (ele é público).
     - Texto vindo das fontes externas entra no HTML só via esc();
       argumentos em onclick="..." via jsArg(); links via safeUrl().
     - Os onclick="..." no index.html exigem 'unsafe-inline' na CSP. Para
       remover, troque-os por addEventListener aqui.
   ========================================================================== */

// ════════════════════════════════════════════════════════════════════════
// 1. SEGURANÇA E BOTÃO "ATUALIZAR DADOS"
// esc()/jsArg()/safeUrl() protegem contra XSS. dispararScraping() pede uma
// coleta nova ao backend (SCRAPE_ENDPOINT) e mostra a janela de progresso.
// ════════════════════════════════════════════════════════════════════════
// Nenhum token, senha ou chave pode ficar neste arquivo: tudo aqui é público.
// O botão "Atualizar dados" chama um backend (função do Cloudflare Pages em functions/api/disparar.js)
// que guarda o token do GitHub como segredo. Deixe vazio para desativar o disparo manual.
const SCRAPE_ENDPOINT = ''; // ex.: '/api/disparar' depois de publicar functions/api/disparar.js no Cloudflare Pages

// Escapa texto antes de colocá-lo em innerHTML (títulos e textos vêm de sites externos).
function esc(v){
  return String(v ?? '').replace(/[&<>"'`]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','`':'&#96;'}[c]));
}
// Argumento seguro para atributos onclick="f(...)": string JS escapada e depois HTML-escapada.
function jsArg(v){
  return esc(JSON.stringify(String(v ?? '')).replace(/</g,'\u003c'));
}
// Só aceita links http(s); bloqueia javascript:, data: etc.
function safeUrl(u){
  try { const x = new URL(String(u ?? '').trim()); return (x.protocol === 'https:' || x.protocol === 'http:') ? x.href : ''; }
  catch(e){ return ''; }
}

async function dispararScraping() {
  const btn      = document.getElementById('btnScraping');
  const label    = document.getElementById('btnScrapingLabel');
  const modal    = document.getElementById('scrapeModal');
  const fill     = document.getElementById('scrapeProgressFill');
  const pct      = document.getElementById('scrapePct');
  const logEl    = document.getElementById('scrapeLog');
  const titleEl  = document.getElementById('scrapeTitle');
  const subEl    = document.getElementById('scrapeSub');

  if (btn.disabled) return;
  btn.disabled = true;
  btn.style.opacity = '0.7';
  btn.classList.add('spinning');
  label.textContent = 'Iniciando…';

  const clickMoment = new Date();

  const nomesFontes = (typeof FONTES !== 'undefined' && FONTES.length)
    ? FONTES.map(f => f.nome)
    : ['ANEEL — Agência Nacional de Energia Elétrica','ANP — Agência Nacional do Petróleo e Gás','CCEE — Câmara de Comercialização de Energia','ONS — Operador Nacional do Sistema Elétrico','DOE-AM — Diário Oficial do Amazonas','ARSEPAM — Legislação'];

  logEl.innerHTML = nomesFontes.map((n, i) =>
    `<div class="scrape-log-item" id="scrapeLogItem${i}" style="animation-delay:${(i*0.04).toFixed(2)}s"><span class="scrape-log-check">✓</span><span>Verificando ${esc(n)}…</span></div>`
  ).join('');
  titleEl.textContent = 'Verificando fontes regulatórias…';
  subEl.textContent   = 'Revisando diários oficiais, portais e documentos PDF em busca de novas publicações e palavras-chave.';
  fill.style.width = '0%';
  pct.textContent  = '0%';
  modal.classList.add('show');
  label.textContent = '⏳ Coletando dados…';

  const MIN_MS   = 180000; // mínimo de 3 minutos nesta tela
  const startTs  = Date.now();
  let apiFailed  = false;

  const totalSteps  = nomesFontes.length;
  const stepInterval = MIN_MS / (totalSteps + 3);
  let stepIdx = 0;
  const stepTimer = setInterval(() => {
    if (stepIdx < totalSteps) {
      const el = document.getElementById(`scrapeLogItem${stepIdx}`);
      if (el) el.classList.add('done');
      stepIdx++;
    } else {
      clearInterval(stepTimer);
    }
  }, stepInterval);

  const progressTimer = setInterval(() => {
    const elapsed = Date.now() - startTs;
    const p = Math.min(96, Math.round(elapsed / MIN_MS * 100));
    fill.style.width = p + '%';
    pct.textContent  = p + '%';
  }, 300);

  try {
    if (!SCRAPE_ENDPOINT) throw new Error('Disparo manual não configurado (SCRAPE_ENDPOINT vazio).');
    const resp = await fetch(SCRAPE_ENDPOINT, {
      method: 'POST',
      credentials: 'include', // cookie do Cloudflare Access identifica o usuário
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    if (!resp.ok) throw new Error(`Status ${resp.status}`);
  } catch (e) {
    console.error('Erro ao disparar scraping:', e);
    apiFailed = true;
  }

  const remaining = apiFailed ? 0 : Math.max(0, MIN_MS - (Date.now() - startTs));
  await new Promise(res => setTimeout(res, remaining));

  clearInterval(stepTimer);
  clearInterval(progressTimer);
  document.querySelectorAll('.scrape-log-item').forEach(el => el.classList.add('done'));
  fill.style.width = '100%';
  pct.textContent  = '100%';
  btn.classList.remove('spinning');

  if (apiFailed) {
    titleEl.textContent = '❌ Não foi possível concluir a verificação';
    subEl.textContent   = SCRAPE_ENDPOINT ? 'Tente novamente em instantes. Nenhum dado foi alterado.' : 'O disparo manual está desativado. A coleta automática continua rodando de segunda a sexta.';
    label.textContent   = '🔄 Atualizar dados';
    btn.disabled = false;
    btn.style.opacity = '1';
    btn.style.background = '';
    setTimeout(() => modal.classList.remove('show'), 2800);
    return;
  }

  // Compara os links antes e depois de recarregar o JSON para saber se chegou algo novo.
  const antes = new Set(PUBLICACOES.map(p => p.url || p.titulo));
  await carregarPublicacoes();

  const encontrouNovas = PUBLICACOES.some(p => !antes.has(p.url || p.titulo));
  if (encontrouNovas) {
    titleEl.textContent = '✅ Novas atualizações encontradas!';
    subEl.textContent   = 'Os dados foram atualizados com as publicações mais recentes das fontes monitoradas.';
  } else {
    titleEl.textContent = '✅ Verificação concluída';
    subEl.textContent   = 'Nenhuma atualização nova desta vez — todas as fontes continuam monitoradas normalmente.';
  }

  const dd = String(clickMoment.getDate()).padStart(2, '0');
  const mm = String(clickMoment.getMonth() + 1).padStart(2, '0');
  const yyyy = clickMoment.getFullYear();
  const hh = String(clickMoment.getHours()).padStart(2, '0');
  const mi = String(clickMoment.getMinutes()).padStart(2, '0');
  document.querySelectorAll('.p-sub').forEach(el => {
    if (el.textContent.includes('Monitoramento contínuo do setor energético da CEA')) {
      el.textContent = `Monitoramento contínuo do setor energético da CEA — atualizado em ${dd}/${mm}/${yyyy} às ${hh}:${mi}`;
    }
  });
  document.querySelectorAll('.s-coleta').forEach(el => { el.textContent = `${dd}/${mm}/${yyyy} às ${hh}:${mi}`; });

  label.textContent = '🔄 Atualizar dados';
  btn.disabled = false;
  btn.style.opacity = '1';
  btn.style.background = '';

  setTimeout(() => modal.classList.remove('show'), 3000);
}
  
// ════════════════════════════════════════════════════════════════════════
// 2. LOGIN (apenas visual)
// ════════════════════════════════════════════════════════════════════════
// ATENÇÃO: esta tela NÃO protege o site. Tudo que roda no navegador pode ser burlado.
// A proteção real deve vir de fora da página: Cloudflare Access (só e-mails da CEA)
// ou Supabase Auth com RLS. Aqui só se exige um e-mail corporativo para exibir o nome.
const DOMINIOS_PERMITIDOS = ['cea-termoeletrica.com.br'];
function nomeDoEmail(email){
  return email.split('@')[0].split(/[._-]+/).filter(Boolean)
    .map(s => s.charAt(0).toUpperCase() + s.slice(1)).join(' ') || 'Usuário';
}
function doLogin(){
  const email=document.getElementById('loginEmail').value.trim().toLowerCase();
  const pass=document.getElementById('loginPass').value;
  // Formato simples de e-mail + domínio exato (evita 'x@outro.com@cea-...' e textos enormes).
  const formatoOk=email.length<=254 && /^[a-z0-9._%+-]{1,64}@[a-z0-9.-]+$/.test(email);
  const dominioOk=formatoOk && DOMINIOS_PERMITIDOS.some(d=>email.split('@')[1]===d);
  const user=(dominioOk && pass.length>0) ? {email, name:nomeDoEmail(email)} : null;
  document.getElementById('loginPass').value='';
  const err=document.getElementById('loginErr');
  if(user){
    err.style.display='none';
    document.getElementById('loginOv').classList.add('hidden');
    document.querySelectorAll('.u-name').forEach(el=>el.textContent=user.name);
    document.querySelectorAll('.tb-uname').forEach(el=>el.textContent=user.name);
    const initials=user.name.split(' ').map(n=>n[0]).slice(0,2).join('');
    document.querySelectorAll('.u-ava,.tb-ava').forEach(el=>el.textContent=initials);
    document.querySelectorAll('.u-email').forEach(el=>el.textContent=user.email);
    document.querySelectorAll('.u-email-input').forEach(el=>el.value=user.email);
  } else {
    err.style.display='block';
  }
}
document.getElementById('loginPass').addEventListener('keydown',e=>{if(e.key==='Enter')doLogin();});
document.getElementById('loginEmail').addEventListener('keydown',e=>{if(e.key==='Enter')doLogin();});

// ════════════════════════════════════════════════════════════════════════
// 3. ANIMAÇÃO DO FUNDO DO LOGIN
// ════════════════════════════════════════════════════════════════════════
(function(){
  const c=document.getElementById('particles');
  for(let i=0;i<18;i++){
    const p=document.createElement('div');p.className='particle';
    const sz=1+Math.random()*2;
    p.style.cssText='left:'+Math.random()*100+'%;width:'+sz+'px;height:'+sz+'px;animation-duration:'+(9+Math.random()*11)+'s;animation-delay:'+Math.random()*9+'s';
    c.appendChild(p);
  }
})();

// ════════════════════════════════════════════════════════════════════════
// 4. DADOS — carrega data/publicacoes.json e preenche o Dashboard
// carregarPublicacoes() é o ponto central: tudo que depende dos dados
// é chamado a partir dela.
// ════════════════════════════════════════════════════════════════════════
// ── PUBLICACOES — carregadas do JSON gerado pelo scraping diário ─────────────
let PUBLICACOES = [];

async function carregarPublicacoes() {
  try {
    const r = await fetch("data/publicacoes.json?v=" + Date.now());
    if (!r.ok) throw new Error("JSON não encontrado");
    const json = await r.json();
    window.RADAR = json;
    PUBLICACOES = (json.publicacoes ?? json).filter(p => p && p.titulo);
    window.ORGAO_PUBS = {};
    PUBLICACOES.forEach(p => { (ORGAO_PUBS[p.orgao] = ORGAO_PUBS[p.orgao] || []).push(p); });
    const ultimaColeta = json.ultima_coleta ?? null;
    if (ultimaColeta) {
      document.querySelectorAll(".s-coleta").forEach(el => el.textContent = ultimaColeta);
    }
    avisoFontes(json);
    console.log(`✅ ${PUBLICACOES.length} publicações carregadas.`);
  } catch (e) {
    console.warn("⚠️ Não foi possível carregar data/publicacoes.json.", e);
    PUBLICACOES = [];
    window.RADAR = null;
    window.ORGAO_PUBS = {};
    avisoFontes(null);
  }

  // Cada bloco é independente: se um falhar (ex.: gráfico sem internet), os outros aparecem.
  [() => renderPub("todos"), renderCharts, atualizarKpiPublicacoes, renderDbAlertas, renderRelatorios,
   renderFontes, renderPrazos, renderNotificacoes, renderRelatoriosOficiais].forEach(fn => {
    try { fn(); } catch (e) { console.warn("Falha ao montar parte do painel:", e); }
  });
}

// Faixa de aviso no topo do painel: dados fora do ar ou fontes críticas falhando
function avisoFontes(json) {
  let el = document.getElementById("avisoFontes");
  const alvo = document.querySelector("#pg-db .kpi-grid");
  if (!el && alvo) {
    el = document.createElement("div");
    el.id = "avisoFontes";
    el.style.cssText = "display:none;margin:0 0 14px;padding:10px 14px;border-radius:10px;font-size:12.5px;line-height:1.45;border:1px solid #fecaca;background:#fef2f2;color:#991b1b";
    alvo.parentNode.insertBefore(el, alvo);
  }
  if (!el) return;
  if (!json) {
    el.textContent = "Não foi possível carregar os dados da coleta. As informações abaixo podem estar desatualizadas. Avise o administrador.";
    el.style.display = "block";
    return;
  }
  const st = json.fontes_status || {};
  const criticas = Object.entries(st).filter(([n, s]) => !s.ok && s.critica).map(([n]) => n);
  const outras = Object.entries(st).filter(([n, s]) => !s.ok && !s.critica).map(([n]) => n);
  if (!criticas.length && !outras.length) { el.style.display = "none"; return; }
  el.textContent = (criticas.length
      ? "Atenção: estas fontes importantes não foram lidas na última coleta: " + criticas.join(", ") + ". "
      : "") + (outras.length ? "Outras fontes com falha: " + outras.join(", ") + ". " : "")
    + "Veja detalhes em Fontes Monitoradas.";
  el.style.display = "block";
  if (!criticas.length) { el.style.background = "#fffbeb"; el.style.borderColor = "#fde68a"; el.style.color = "#92400e"; }
}

// Alertas recentes do dashboard — top 6 por impacto
function renderDbAlertas() {
  const el = document.getElementById("dbAlertList");
  if (!el) return;
  const imp = {critico:'crit', alto:'alto', medio:'med', baixo:'low'};
  const lbl = {critico:'Crítico', alto:'Alto', medio:'Médio', baixo:'Baixo'};
  const ordem = {critico:0, alto:1, medio:2, baixo:3};
  const top = [...PUBLICACOES]
    .sort((a,b) => ordem[a.impacto] - ordem[b.impacto])
    .slice(0, 6);
  if (!top.length) { el.innerHTML = '<div style="padding:20px;color:var(--tm);font-size:13px">Nenhum alerta disponível.</div>'; return; }
  el.innerHTML = top.map(p => `
    <div class="a-item">
      <div class="a-bar ${imp[p.impacto]}"></div>
      <div class="a-cnt">
        <div class="a-title">${esc(p.titulo)}</div>
        <div class="a-meta">
          <span class="a-src">${esc(p.orgao)}</span>
          <span>${esc(p.data)}</span><span>·</span>
          <span>${esc(p.tema)}</span>
        </div>
        ${p.motivo ? `<div class="a-meta" style="font-style:italic;opacity:.85">${esc(p.motivo)}</div>` : ''}
      </div>
      <span class="bdg ${imp[p.impacto]}">${lbl[p.impacto]}</span>
    </div>`).join('');
}

// Prazos — só prazos reais extraídos do texto oficial pelo scraper (campo "prazo").
// Nunca inventa prazo: sem data no texto, a publicação não entra nesta lista.
function diasAte(br) {
  const [d, m, a] = String(br || '').split('/').map(Number);
  if (!d || !m || !a) return null;
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
  return Math.round((new Date(a, m - 1, d) - hoje) / 86400000);
}
function prazosAtivos() {
  const concluidos = prazosConcluidosIds();
  return PUBLICACOES
    .filter(p => p.prazo && !concluidos.has(p.id || p.titulo))
    .map(p => ({ ...p, dias: diasAte(p.prazo) }))
    .filter(p => p.dias !== null && p.dias >= 0)
    .sort((a, b) => a.dias - b.dias);
}
function renderPrazos() {
  const listCrit = document.getElementById("deadlineList");
  const listFut  = document.getElementById("futureDeadlineList");
  if (!listCrit || !listFut) return;

  const todos = prazosAtivos();
  const criticos = todos.filter(p => p.dias <= 15);
  const futuros  = todos.filter(p => p.dias > 15);

  const renderItem = (p) => `
    <div class="d-item ${p.dias <= 7 ? 'urg' : ''}" data-id="${esc(p.id || '')}" title="${esc(p.prazo_trecho || '')}">
      <div class="d-cnt"><div class="d-num">${esc(p.dias)}</div><div class="d-unit">${p.dias === 1 ? 'dia' : 'dias'}</div></div>
      <div class="d-info" style="cursor:pointer" onclick="openPubModal(${PUBLICACOES.findIndex(x => x.id === p.id)})">
        <div class="d-title">${esc(p.titulo.substring(0, 90))}</div>
        <div class="d-meta">Prazo: ${esc(p.prazo)}${p.prazo_estimado ? ' (calculado pelo nº de dias do texto)' : ''} · ${esc(p.orgao)}</div>
        ${p.prazo_trecho ? `<div class="d-meta" style="font-style:italic;opacity:.85">“${esc(p.prazo_trecho.substring(0, 150))}”</div>` : ''}
      </div>
      <div class="d-arrow" title="Marcar como concluído" onclick="askCompleteDeadline(${jsArg(p.id || p.titulo)},${jsArg(p.titulo.substring(0, 60))},${jsArg(p.prazo)})">✓</div>
    </div>`;

  listCrit.innerHTML = criticos.length
    ? criticos.map(renderItem).join('')
    : '<div style="padding:16px;color:var(--tm);font-size:13px">Nenhum prazo vencendo nos próximos 15 dias.</div>';

  listFut.innerHTML = futuros.length
    ? futuros.map(renderItem).join('')
    : '<div style="padding:16px;color:var(--tm);font-size:13px">Nenhum outro prazo identificado nas publicações.</div>';
}

// Notificações do painel lateral — top 5 críticos/altos
function renderNotificacoes() {
  const el = document.getElementById("notifDynamic");
  if (!el) return;
  const imp = {critico:'crit', alto:'alto', medio:'med', baixo:'low'};
  const ordem = {critico:0, alto:1, medio:2, baixo:3};
  const top = [...PUBLICACOES]
    .sort((a,b) => ordem[a.impacto] - ordem[b.impacto])
    .filter(p => p.impacto === 'critico' || p.impacto === 'alto')
    .slice(0, 5);
  el.innerHTML = top.map(p => `
    <div class="np-item unread" onclick="markRead(this);navTo('pub',null)">
      <div class="np-dot ${imp[p.impacto]}"></div>
      <div class="np-text">
        <div class="np-msg">
          <span style="font-size:9px;font-weight:800;letter-spacing:1px;text-transform:uppercase;background:var(--navy);color:var(--cyanL);padding:1px 6px;border-radius:4px;margin-right:5px">${esc(p.orgao)}</span>
          ${esc(p.titulo.substring(0,90))}
        </div>
        <div class="np-time">${esc(p.data)}</div>
      </div>
    </div>`).join('');
  updatePip();
}

function atualizarKpiPublicacoes() {
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  set("kpiCriticas", PUBLICACOES.filter(p => p.impacto === "critico").length);
  set("kpiPublicacoes", PUBLICACOES.length);
  const ativos = prazosAtivos();
  const consultas = ativos.filter(p => (p.tags || []).includes("consulta"));
  set("kpiConsultas", consultas.length);
  set("sbConsultas", consultas.length);
  const n15 = ativos.filter(p => p.dias <= 15).length;
  set("sbPrazos15", n15);
  const badge = document.getElementById("navPrazosBadge");
  if (badge) { badge.textContent = n15; badge.style.display = n15 ? "" : "none"; }
  set("chartMesAno", (window.RADAR && RADAR.mes_ano) || "—");
  const em15 = consultas.filter(p => p.dias <= 15).length;
  set("kpiConsultasFoot", em15 ? `${em15} com prazo em até 15 dias` : "com prazo de contribuição ativo");
  const st = (window.RADAR && RADAR.fontes_status) || {};
  const nomes = Object.keys(st);
  if (nomes.length) {
    const ok = nomes.filter(n => st[n].ok).length;
    set("kpiFontes", `${ok}/${nomes.length}`);
    set("kpiFontesFoot", ok === nomes.length ? "todas com coleta funcionando" : `${nomes.length - ok} com falha na última coleta`);
    set("sbFontes", nomes.length);
  } else {
    set("kpiFontes", "—");
  }
}

// Inicia o carregamento assim que a página abre
document.addEventListener("DOMContentLoaded", carregarPublicacoes);


// ════════════════════════════════════════════════════════════════════════
// 5. LISTAS FIXAS — alertas por e-mail, fontes e palavras-chave padrão
// FONTES aparece nos cards e na janela de coleta. As palavras-chave
// oficiais vêm de config/palavras_chave.json (seção 16).
// ════════════════════════════════════════════════════════════════════════
const ALERTAS=[
  {nome:'Publicações Críticas',desc:'E-mail na coleta em que uma publicação de impacto Crítico aparece pela primeira vez (consulta, regra nova ou tarifa do setor da CEA com prazo ativo). Cada publicação é avisada uma vez.',tag:'Crítico',tagCls:'red',canal:'E-mail',ultima:'a cada coleta (dias úteis, antes das 8h)',ativo:true},
  {nome:'Prazos próximos (15 dias)',desc:'E-mail com todos os prazos reais encontrados nos textos oficiais que vencem em até 15 dias. Também aparecem no topo do Dashboard.',tag:'≤ 15 dias',tagCls:'green',canal:'E-mail + Plataforma',ultima:'a cada coleta (dias úteis, antes das 8h)',ativo:true},
  {nome:'Fonte essencial fora do ar',desc:'Se DOU, DOE-AM, ANEEL, ANP, MME, CCEE, Cigás ou ARSEPAM ficarem 3 coletas seguidas sem leitura, o GitHub avisa o administrador por e-mail e o Dashboard mostra uma faixa vermelha.',tag:'Saúde',tagCls:'purple',canal:'E-mail ao administrador + Plataforma',ultima:'a cada coleta',ativo:true},
];

const FONTES=[
  {nome:'DOU — Diário Oficial da União',tipo:'dio',cat:'Publicações Oficiais',freq:'Diária',ok:true},
  {nome:'DOE-AM — Diário Oficial do Amazonas',tipo:'dio',cat:'Publicações Estaduais',freq:'Diária',ok:true},
  {nome:'ANEEL',tipo:'fed',cat:'Energia Elétrica',freq:'Diária',ok:true},
  {nome:'ANP',tipo:'fed',cat:'Gás Natural e Petróleo',freq:'Diária',ok:true},
  {nome:'ANA',tipo:'fed',cat:'Recursos Hídricos',freq:'Semanal',ok:true},
  {nome:'IBAMA',tipo:'fed',cat:'Licenciamento Ambiental',freq:'Semanal',ok:true},
  {nome:'MME',tipo:'fed',cat:'Política Energética',freq:'Diária',ok:true},
  {nome:'CCEE',tipo:'set',cat:'Comercialização de Energia',freq:'Diária',ok:true},
  {nome:'ONS',tipo:'set',cat:'Operação do Sistema',freq:'Diária',ok:true},
  {nome:'ARSEPAM',tipo:'est',cat:'Regulação Estadual AM',freq:'Diária',ok:true},
  {nome:'SEMIG-AM',tipo:'est',cat:'Secretaria de Energia AM',freq:'Diária',ok:true},
  {nome:'Cigás',tipo:'set',cat:'Distribuidora de Gás AM',freq:'Diária',ok:true},
  {nome:'Amazonas Energia',tipo:'set',cat:'Distribuidora de Energia',freq:'Semanal',ok:true},
  {nome:'Petrobras',tipo:'set',cat:'Empresa de Energia',freq:'Semanal',ok:true},
  {nome:'TAG — Transportadora Associada de Gás',tipo:'set',cat:'Transporte de Gás',freq:'Semanal',ok:true},
  {nome:'ARSEPAM — Legislação', tipo:'est', cat:'Regulação Estadual / Energia', freq:'Diária', url:'https://www.arsepam.am.gov.br/legislacao/'},
  {nome:'DOE-AM — Diário Oficial do Amazonas', tipo:'dio', cat:'Atos Oficiais Estaduais', freq:'Diária', url:'https://diario.imprensaoficial.am.gov.br'},
];

const KEYWORDS=[
  {t:'Consulta pública',c:'cq',cat:'Consultas e Audiências'},{t:'Audiência pública',c:'cq',cat:'Consultas e Audiências'},{t:'Proposta de resolução',c:'cq',cat:'Consultas e Audiências'},{t:'Minuta de resolução',c:'cq',cat:'Consultas e Audiências'},
  {t:'Revisão tarifária',c:'cq',cat:'Tarifas e Regulação'},{t:'Reajuste tarifário',c:'cq',cat:'Tarifas e Regulação'},{t:'Estrutura tarifária',c:'cq',cat:'Tarifas e Regulação'},{t:'Tarifa da Cigás',c:'cq',cat:'Tarifas e Regulação'},{t:'Revisão tarifária da Cigás',c:'cq',cat:'Tarifas e Regulação'},{t:'Prazo para contribuições',c:'cq',cat:'Consultas e Audiências'},
  {t:'Tarifa de gás natural',c:'cg',cat:'Gás Natural'},{t:'Mercado de gás natural',c:'cg',cat:'Gás Natural'},{t:'Transporte de gás natural',c:'cg',cat:'Gás Natural'},{t:'Distribuição de gás natural',c:'cg',cat:'Gás Natural'},{t:'Gasoduto',c:'cg',cat:'Gás Natural'},{t:'Infraestrutura de gás natural',c:'cg',cat:'Gás Natural'},{t:'Parcela de transporte',c:'cg',cat:'Gás Natural'},{t:'Parcela de molécula',c:'cg',cat:'Gás Natural'},{t:'Contrato de transporte de gás',c:'cg',cat:'Gás Natural'},{t:'Contrato de suprimento de gás',c:'cg',cat:'Gás Natural'},{t:'Capacidade de transporte de gás',c:'cg',cat:'Gás Natural'},
  {t:'Geração termelétrica',c:'ce',cat:'Energia Elétrica'},{t:'Usina termelétrica',c:'ce',cat:'Energia Elétrica'},{t:'Despacho termelétrico',c:'ce',cat:'Energia Elétrica'},{t:'Segurança energética',c:'ce',cat:'Energia Elétrica'},{t:'PLD',c:'ce',cat:'Energia Elétrica'},{t:'ACL',c:'ce',cat:'Energia Elétrica'},{t:'ACR',c:'ce',cat:'Energia Elétrica'},{t:'Leilão de energia',c:'ce',cat:'Energia Elétrica'},{t:'Mercado livre de energia',c:'ce',cat:'Energia Elétrica'},{t:'Reserva de capacidade',c:'ce',cat:'Energia Elétrica'},{t:'Planejamento energético',c:'ce',cat:'Energia Elétrica'},{t:'Comercialização de energia elétrica',c:'ce',cat:'Energia Elétrica'},
  {t:'ICMS sobre gás natural',c:'ct',cat:'Tributação'},{t:'ICMS sobre energia elétrica',c:'ct',cat:'Tributação'},{t:'Tributação de gás natural',c:'ct',cat:'Tributação'},{t:'Incentivos fiscais energia',c:'ct',cat:'Tributação'},{t:'Benefício fiscal gás natural',c:'ct',cat:'Tributação'},
  {t:'Licenciamento ambiental',c:'ca',cat:'Licenciamento Ambiental'},{t:'Licença prévia',c:'ca',cat:'Licenciamento Ambiental'},{t:'Licença de instalação',c:'ca',cat:'Licenciamento Ambiental'},{t:'Licença de operação',c:'ca',cat:'Licenciamento Ambiental'},{t:'Renovação de licença ambiental',c:'ca',cat:'Licenciamento Ambiental'},{t:'EIA',c:'ca',cat:'Licenciamento Ambiental'},{t:'RIMA',c:'ca',cat:'Licenciamento Ambiental'},{t:'Autorização ambiental',c:'ca',cat:'Licenciamento Ambiental'},{t:'Condicionantes ambientais',c:'ca',cat:'Licenciamento Ambiental'},
];

// ════════════════════════════════════════════════════════════════════════
// 6. NAVEGAÇÃO ENTRE PÁGINAS
// ════════════════════════════════════════════════════════════════════════
function navTo(id,el){
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('act'));
  document.querySelectorAll('.ni').forEach(n=>n.classList.remove('act'));
  const pg=document.getElementById('pg-'+id);
  if(pg)pg.classList.add('act');
  if(el)el.classList.add('act');
  const names={db:'Dashboard',pub:'Publicações',alt:'Alertas',rel:'Relatórios',tem:'Temas & Palavras-chave',fnt:'Fontes Monitoradas',var:'Método de Varredura',usr:'Usuários',cfg:'Configurações',prc:'Prazos Concluídos'};
  document.getElementById('breadcrumb').textContent=names[id]||id;
  closeMobileSidebar();closeNotif();
  document.getElementById('mainContent').scrollTop=0;
}

// ════════════════════════════════════════════════════════════════════════
// 7. MODO ESCURO
// ════════════════════════════════════════════════════════════════════════
let dark=false;
function toggleDark(){
  dark=!dark;
  document.body.setAttribute('data-dark',dark?'1':'0');
  const ic=document.getElementById('darkIcon');
  if(dark){ic.innerHTML='<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>';}
  else{ic.innerHTML='<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>';}
  document.getElementById('darkBtn').classList.toggle('active',dark);
  renderCharts();
}

// ════════════════════════════════════════════════════════════════════════
// 8. NOTIFICAÇÕES (sino na barra superior)
// ════════════════════════════════════════════════════════════════════════
function toggleNotif(){const p=document.getElementById('notifPanel');p.classList.toggle('show');document.getElementById('notifBtn').classList.toggle('active',p.classList.contains('show'));}
function closeNotif(){document.getElementById('notifPanel').classList.remove('show');document.getElementById('notifBtn').classList.remove('active');}
function markRead(item){item.classList.remove('unread');updatePip();}
function markAllRead(){document.querySelectorAll('.np-item.unread').forEach(i=>i.classList.remove('unread'));updatePip();}
function updatePip(){const pip=document.getElementById('notifPip');pip.style.display=document.querySelectorAll('.np-item.unread').length>0?'block':'none';}
document.addEventListener('click',e=>{
  const panel=document.getElementById('notifPanel');const btn=document.getElementById('notifBtn');
  if(panel.classList.contains('show')&&!panel.contains(e.target)&&!btn.contains(e.target)){closeNotif();}
});

// ════════════════════════════════════════════════════════════════════════
// 9. MENU NO CELULAR
// ════════════════════════════════════════════════════════════════════════
function toggleMobileSidebar(){document.getElementById('sidebar').classList.toggle('mobile-open');document.getElementById('sidebarOverlay').classList.toggle('show');}
function closeMobileSidebar(){document.getElementById('sidebar').classList.remove('mobile-open');document.getElementById('sidebarOverlay').classList.remove('show');}

// ════════════════════════════════════════════════════════════════════════
// 10. POPUP "O QUE SIGNIFICA CADA IMPACTO"
// ════════════════════════════════════════════════════════════════════════
function openImpactPopup(){document.getElementById('impactPopup').classList.add('show');}
function closeImpactPopup(e){if(e.target===document.getElementById('impactPopup'))closeImpactPopupBtn();}
function closeImpactPopupBtn(){document.getElementById('impactPopup').classList.remove('show');}

// ════════════════════════════════════════════════════════════════════════
// 11. CONCLUIR PRAZOS
// Salvo só neste navegador (localStorage). Quando houver banco de dados,
// troque lerConcluidos()/salvarConcluidos() por chamadas à API.
// ════════════════════════════════════════════════════════════════════════
// Os prazos concluídos ficam salvos neste navegador (localStorage) por 30 dias.
let pendingDeadline=null;
const CHAVE_CONCLUIDOS='ceaRadarPrazosConcluidos';
function lerConcluidos(){
  try{
    const lista=JSON.parse(localStorage.getItem(CHAVE_CONCLUIDOS)||'[]');
    const agora=Date.now();
    return lista.filter(d=>d && d.expira && d.expira>agora);
  }catch(e){return [];}
}
function salvarConcluidos(lista){try{localStorage.setItem(CHAVE_CONCLUIDOS,JSON.stringify(lista));}catch(e){}}
function prazosConcluidosIds(){return new Set(lerConcluidos().map(d=>d.id));}

function askCompleteDeadline(id,title,prazo){
  pendingDeadline={id,title,prazo};
  document.getElementById('confirmTitle').textContent='Marcar como concluído?';
  document.getElementById('confirmDesc').textContent='"'+title+'" será removido dos prazos ativos e ficará disponível na aba Prazos Concluídos por 30 dias.';
  document.getElementById('confirmModal').classList.add('show');
}
function closeConfirm(){document.getElementById('confirmModal').classList.remove('show');pendingDeadline=null;}
function confirmDeadline(){
  if(!pendingDeadline)return;
  const now=new Date();
  const usuario=(document.querySelector('.u-name')||{}).textContent||'—';
  const lista=lerConcluidos().filter(d=>d.id!==pendingDeadline.id);
  lista.push({
    id:pendingDeadline.id,title:pendingDeadline.title,prazo:pendingDeadline.prazo||'—',
    dateStr:now.toLocaleDateString('pt-BR')+' às '+now.toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'}),
    usuario:usuario.trim(),expira:now.getTime()+30*24*60*60*1000
  });
  salvarConcluidos(lista);
  closeConfirm();
  renderPrazos();renderCompleted();atualizarKpiPublicacoes();
}

// ════════════════════════════════════════════════════════════════════════
// 12. TABELA DE PUBLICAÇÕES
// ════════════════════════════════════════════════════════════════════════
function renderPub(filter){
  const tbody=document.getElementById('pubTbody');
  const imp={critico:'crit',alto:'alto',medio:'med',baixo:'low'};
  const lbl={critico:'Crítico',alto:'Alto',medio:'Médio',baixo:'Baixo'};
  const filtered=filter==='todos'?PUBLICACOES:PUBLICACOES.filter(p=>p.tags.includes(filter));
  tbody.innerHTML=filtered.map((p,i)=>`
    <tr>
      <td class="td-title">${esc(p.titulo)}</td>
      <td class="td-src">${esc(p.orgao)}</td>
      <td>${esc(p.tema)}</td>
      <td class="td-date">${esc(p.data)}</td>
      <td><span class="bdg ${imp[p.impacto]}">${lbl[p.impacto]}</span></td>
      <td class="td-act">
        <button class="row-btn" title="Ver detalhes e acessar fonte" onclick="openPubModal(${PUBLICACOES.indexOf(p)})">👁</button>
        <button class="row-btn" title="Exportar">⬇</button>
      </td>
    </tr>`).join('');
  if(filtered.length===0){tbody.innerHTML='<tr><td colspan="6" style="text-align:center;padding:28px;color:var(--tm);font-size:13px">Nenhuma publicação encontrada.</td></tr>';}
}
function filterPub(btn,filter){
  document.querySelectorAll('#pubFilters .f-btn').forEach(b=>b.classList.remove('act'));
  btn.classList.add('act');renderPub(filter);
}

// ════════════════════════════════════════════════════════════════════════
// 13. DETALHE DA PUBLICAÇÃO
// ════════════════════════════════════════════════════════════════════════
function openPubModal(idx){
  const p=PUBLICACOES[idx];
  const imp={critico:'crit',alto:'alto',medio:'med',baixo:'low'};
  const lbl={critico:'Crítico',alto:'Alto',medio:'Médio',baixo:'Baixo'};
  document.getElementById('pubModalTitle').textContent=p.titulo;
  document.getElementById('pubModalMeta').innerHTML=`
    <span class="a-src">${esc(p.orgao)}</span>
    <span class="bdg ${imp[p.impacto]}">${lbl[p.impacto]}</span>
    <span style="font-size:11px;color:var(--tm)">${esc(p.data)}</span>
    <span style="font-size:11px;color:var(--tm)">${esc(p.tema)}</span>
    ${p.prazo ? `<span class="kwd-deadline">Prazo: ${esc(p.prazo)}${p.prazo_estimado ? ' (calculado)' : ''}</span>` : ''}
    ${p.data_estimada ? '<span style="font-size:11px;color:var(--tm)">(data aproximada)</span>' : ''}`;
  document.getElementById('pubModalDesc').textContent=(p.motivo?('Por que '+lbl[p.impacto]+': '+p.motivo+'\n\n'):'')+(p.prazo_trecho?('Prazo no texto: “'+p.prazo_trecho+'”\n\n'):'')+(p.desc||'Consulte a fonte oficial para mais detalhes sobre esta publicação.');
  const linkEl=document.getElementById('pubModalLink');
  const urlSegura=safeUrl(p.url);
  const temUrl=urlSegura!=='';
  if(temUrl){
    linkEl.href=urlSegura;
    linkEl.rel='noopener noreferrer';
    linkEl.target='_blank';
    linkEl.rel='noopener';
    linkEl.classList.remove('disabled');
    linkEl.innerHTML='🔗 Acessar fonte oficial';
    linkEl.onclick=null;
  } else {
    linkEl.href='javascript:void(0)';
    linkEl.removeAttribute('target');
    linkEl.classList.add('disabled');
    linkEl.innerHTML='🔗 Fonte original indisponível';
    linkEl.onclick=(e)=>e.preventDefault();
  }
  document.getElementById('pubModal').classList.add('show');
}
function closePubModal(e){if(e.target===document.getElementById('pubModal'))closePubModalBtn();}
function closePubModalBtn(){document.getElementById('pubModal').classList.remove('show');}

// ════════════════════════════════════════════════════════════════════════
// 14. ALERTAS (cards da página Alertas)
// ════════════════════════════════════════════════════════════════════════
(function(){
  const cont=document.getElementById('alertasList');
  ALERTAS.forEach(a=>{
    const d=document.createElement('div');d.className='alerta-card';
    d.innerHTML=`<div class="alerta-row"><div class="alerta-left"><div class="alerta-name">🔔 ${esc(a.nome)}</div><div class="alerta-desc">${esc(a.desc)}</div></div><div class="alerta-actions"><span class="tag ${a.tagCls}">${esc(a.tag)}</span><span style="font-size:11px;color:var(--tm);white-space:nowrap">${esc(a.canal)}</span><label class="tgl"><input type="checkbox" ${a.ativo?'checked':''}/><div class="tgl-t"></div></label><button class="row-btn" title="Editar">✏</button></div></div><div style="padding:0 20px 12px;font-size:11px;color:var(--tm)">Última ativação: <b style="color:var(--th)">${esc(a.ultima)}</b></div>`;
    cont.appendChild(d);
  });
})();

// ════════════════════════════════════════════════════════════════════════
// 15. FONTES (cards da página Fontes)
// ════════════════════════════════════════════════════════════════════════
(function(){
  const grupos = {
    fntFederais: FONTES.filter(f => f.tipo === 'fed'),
    fntSetor: FONTES.filter(f => f.tipo === 'set'),
    fntEstadual: FONTES.filter(f => f.tipo === 'est' || f.tipo === 'mun')
  };

  Object.entries(grupos).forEach(([id, fontes]) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.innerHTML = fontes.map(f => `
      <div class="fnt-row">
        <div class="fnt-ico ${esc(f.tipo)}">🏛️</div>
        <div class="fnt-info">
          <div class="fnt-nome">${esc(f.nome)}</div>
          <div class="fnt-url">${esc(f.cat)} · Frequência ${esc(f.freq)}</div>
        </div>
        <div class="fnt-status">
          <span class="fnt-last">Ativa</span>
          <div class="fnt-dot ok"></div>
          <label class="tgl"><input type="checkbox" checked/><div class="tgl-t"></div></label>
        </div>
      </div>`).join('');
  });
})();

// ════════════════════════════════════════════════════════════════════════
// 16. TEMAS E PALAVRAS-CHAVE
// ════════════════════════════════════════════════════════════════════════
// A lista oficial vem de config/palavras_chave.json — a mesma que o scraper usa.
function montarNuvemPalavras(){
  const cloud=document.getElementById('kwCloud');
  if(!cloud)return;
  cloud.innerHTML='';
  KEYWORDS.forEach(kw=>{
    const el=document.createElement('div');
    el.className=`kw-tag ${esc(kw.c)}`;
    el.innerHTML=kw.custom
      ? `${esc(kw.t)}<span class="kw-remove" onclick="removeKeyword(event,${jsArg(kw.t)},this.parentElement)">✕</span>`
      : esc(kw.t);
    el.onclick=(e)=>{
      if(e.target.classList.contains('kw-remove'))return;
      showKwDetail(kw.t,el);
    };
    cloud.appendChild(el);
  });
  renderKwCats();
}
montarNuvemPalavras();
fetch('config/palavras_chave.json?v='+Date.now()).then(r=>r.ok?r.json():null).then(cfg=>{
  if(!cfg||!Array.isArray(cfg.palavras))return;
  const cats=cfg.categorias||{};
  KEYWORDS.length=0;
  cfg.palavras.forEach(p=>KEYWORDS.push({t:p.t,c:cats[p.cat]||'cq',cat:p.cat}));
  montarNuvemPalavras();
}).catch(()=>{});

function showKwDetail(term,el){
  document.querySelectorAll('.kw-tag').forEach(k=>k.classList.remove('sel'));el.classList.add('sel');
  document.getElementById('kwDetailTitle').textContent=term;
  const termLower = term.toLowerCase();
  const pubs = PUBLICACOES.filter(p =>
    (p.palavras || []).includes(term) ||
    p.titulo.toLowerCase().includes(termLower) ||
    p.tema.toLowerCase().includes(termLower) ||
    (p.desc || '').toLowerCase().includes(termLower) ||
    (p.tags && p.tags.some(t => t.toLowerCase().includes(termLower)))
  );
  const crit=pubs.filter(p=>p.impacto==='critico').length;
  const withPrazo=pubs.filter(p=>p.prazo).length;
  document.getElementById('kwStats').innerHTML=`<div class="kwd-stat"><div class="kwd-sval">${pubs.length}</div><div class="kwd-slbl">Publicações</div></div><div class="kwd-stat"><div class="kwd-sval" style="color:var(--crit)">${crit}</div><div class="kwd-slbl">Críticas</div></div><div class="kwd-stat"><div class="kwd-sval" style="color:var(--alto)">${withPrazo}</div><div class="kwd-slbl">Com prazo ativo</div></div>`;
  const pubsEl=document.getElementById('kwPubs');
  if(pubs.length===0){pubsEl.innerHTML='<div class="kwd-no-pub">Nenhuma publicação recente para esta palavra-chave.</div>';}
  else{
    const imp={critico:'crit',alto:'alto',medio:'med',baixo:'low'};const lbl={critico:'Crítico',alto:'Alto',medio:'Médio',baixo:'Baixo'};
    pubsEl.innerHTML=pubs.map(p=>`<div class="kwd-pub-item"><div><div class="kwd-pub-title">${esc(p.titulo)}</div><div class="kwd-pub-meta"><span class="a-src">${esc(p.orgao)}</span><span>${esc(p.data)}</span><span class="bdg ${imp[p.impacto]}">${lbl[p.impacto]}</span>${p.prazo?`<span class="kwd-deadline">Prazo: ${esc(p.prazo)}</span>`:''}</div></div></div>`).join('');
  }
  document.getElementById('kwDetail').classList.add('show');
}
function closeKwDetail(){document.getElementById('kwDetail').classList.remove('show');document.querySelectorAll('.kw-tag').forEach(k=>k.classList.remove('sel'));}

function addKeyword(){
  const input=document.getElementById('kwInput');
  const sel=document.getElementById('kwCatSelect');
  // Até 60 caracteres, sem caracteres de controle.
  const term=input.value.replace(/[\u0000-\u001f\u007f]/g,'').trim().slice(0,60);
  if(!term)return;
  if(KEYWORDS.find(k=>k.t.toLowerCase()===term.toLowerCase())){
    input.style.borderColor='var(--crit)';
    setTimeout(()=>input.style.borderColor='',1500);
    return;
  }
  const catMap={'cq':'Consultas e Audiências','cg':'Gás Natural','ce':'Energia Elétrica','ca':'Licenciamento Ambiental','ct':'Tributação','cs':'Segurança'};
  const kw={t:term, c:sel.value, cat:catMap[sel.value], custom:true};
  KEYWORDS.push(kw);

  // adiciona tag na nuvem
  const cloud=document.getElementById('kwCloud');
  const el=document.createElement('div');
  el.className=`kw-tag ${esc(kw.c)}`;
  el.innerHTML=`${esc(kw.t)}<span class="kw-remove" onclick="removeKeyword(event,${jsArg(kw.t)},this.parentElement)">✕</span>`;
  el.onclick=(e)=>{if(!e.target.classList.contains('kw-remove'))showKwDetail(kw.t,el);};
  cloud.appendChild(el);

  // atualiza contagem nas categorias
  renderKwCats();

  input.value='';
  input.style.borderColor='var(--low)';
  setTimeout(()=>input.style.borderColor='',1500);
}

function removeKeyword(e,term,el){
  e.stopPropagation();
  const idx=KEYWORDS.findIndex(k=>k.t===term);
  if(idx>-1)KEYWORDS.splice(idx,1);
  el.remove();
  closeKwDetail();
  renderKwCats();
}

function renderKwCats(){
  const catsEl=document.getElementById('kwCats');
  catsEl.innerHTML='';
  const cats={};
  KEYWORDS.forEach(k=>{cats[k.cat]=(cats[k.cat]||0)+1;});
  Object.entries(cats).forEach(([name,count])=>{
    const d=document.createElement('div');
    d.style.cssText='display:flex;justify-content:space-between;align-items:center;padding:10px 0;border-bottom:1px solid var(--brd2)';
    d.innerHTML=`<span style="font-size:12.5px;font-weight:500;color:var(--th)">${esc(name)}</span><span style="font-size:11px;font-weight:700;color:var(--tm)">${esc(count)} termos</span>`;
    catsEl.appendChild(d);
  });
}

// ════════════════════════════════════════════════════════════════════════
// 16b. RELATÓRIOS
// ════════════════════════════════════════════════════════════════════════
function renderRelatorios() {
  if (!PUBLICACOES || !PUBLICACOES.length) return;

  const total   = PUBLICACOES.length;
  const criticas = PUBLICACOES.filter(p => p.impacto === 'critico').length;
  const altas    = PUBLICACOES.filter(p => p.impacto === 'alto').length;
  const medias   = PUBLICACOES.filter(p => p.impacto === 'medio').length;
  const baixas   = PUBLICACOES.filter(p => p.impacto === 'baixo').length;

  // KPIs
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  set('relTotalPubs', total);
  set('relCriticas',  criticas);
  set('relFontes',    (window.RADAR && RADAR.fontes) || Object.keys((window.RADAR && RADAR.fontes_status) || {}).length || '—');
  set('rsCrit',  criticas);
  set('rsAlto',  altas);
  set('rsMed',   medias);
  set('rsBaixo', baixas);

  // Barras de impacto
  const barras = document.getElementById('relBarras');
  if (barras) {
    const pct = v => total > 0 ? Math.round(v / total * 100) : 0;
    barras.innerHTML = [
      ['Crítico', criticas, 'crit'],
      ['Alto',    altas,    'alto'],
      ['Médio',   medias,   'med'],
      ['Baixo',   baixas,   'low'],
    ].map(([lbl, v, cls]) => `
      <div class="rel-bar-row">
        <span class="rel-bar-lbl">${lbl}</span>
        <div class="rel-bar-track">
          <div class="rel-bar-fill ${cls}" style="width:${pct(v)}%"></div>
        </div>
        <span class="rel-bar-num">${v}</span>
      </div>`).join('');
  }

  // Top órgãos
  const orgaos = {};
  PUBLICACOES.forEach(p => { orgaos[p.orgao] = (orgaos[p.orgao] || 0) + 1; });
  const top5 = Object.entries(orgaos).sort((a, b) => b[1] - a[1]).slice(0, 6);
  const maxV = top5[0]?.[1] || 1;
  const toEl = document.getElementById('relTopOrgaos');
  if (toEl) {
    toEl.innerHTML = top5.map(([org, cnt]) => `
      <div class="rel-bar-row" style="margin-bottom:6px">
        <span class="rel-bar-lbl" style="width:70px;font-size:10.5px">${esc(org)}</span>
        <div class="rel-bar-track">
          <div class="rel-bar-fill crit" style="width:${Math.round(cnt/maxV*100)}%;background:var(--navyL)"></div>
        </div>
        <span class="rel-bar-num">${esc(cnt)}</span>
      </div>`).join('');
  }

  // Insights automáticos
  const ins = document.getElementById('relInsights');
  if (ins) {
    const orgMaisCritico = Object.entries(
      PUBLICACOES.filter(p => p.impacto === 'critico')
        .reduce((acc, p) => { acc[p.orgao] = (acc[p.orgao]||0)+1; return acc; }, {})
    ).sort((a,b) => b[1]-a[1])[0];

    ins.innerHTML = [
      `<div class="rel-insight">📌 <b>${total} publicações</b> foram coletadas no período. ${criticas > 0 ? `<b>${criticas} delas são críticas</b> e requerem atenção imediata da equipe regulatória.` : 'Nenhuma publicação crítica identificada no período.'}</div>`,
      orgMaisCritico ? `<div class="rel-insight">⚠️ O órgão com mais publicações críticas é <b>${esc(orgMaisCritico[0])}</b> (${esc(orgMaisCritico[1])} publicações críticas). Recomenda-se acompanhamento prioritário.</div>` : '',
      `<div class="rel-insight">🌐 O sistema monitorou <b>${esc((window.RADAR && RADAR.fontes) || '—')} fontes</b> neste ciclo (${esc((window.RADAR && RADAR.fontes_ok) ?? '—')} lidas com sucesso na última coleta), incluindo diários oficiais federais e estaduais, agências reguladoras, empresas do setor e órgãos municipais.</div>`,
    ].join('');
  }

  // Atualiza log de configurações
  const logTotal = document.getElementById('cfgLogTotal');
  if (logTotal) logTotal.textContent = total;
}

// ════════════════════════════════════════════════════════════════════════
// 17. PRAZOS CONCLUÍDOS — salvos neste navegador por 30 dias
// ════════════════════════════════════════════════════════════════════════
// Relatórios oficiais do setor (data/relatorios.json, gerado por tools/relatorios.py).
// Mostra o mais recente de cada boletim/dado oficial com link; não gera alertas.
async function renderRelatoriosOficiais() {
  const el = document.getElementById('relOficiais');
  if (!el) return;
  try {
    const r = await fetch('data/relatorios.json?v=' + Date.now());
    if (!r.ok) throw new Error('sem relatorios.json');
    const json = await r.json();
    const itens = json.relatorios || [];
    const cab = document.getElementById('relOficiaisData');
    if (cab && json.gerado_em) cab.textContent = 'Boletins, dados e calendários publicados pelos órgãos · verificado em ' + json.gerado_em + ' · não geram alertas';
    el.innerHTML = itens.map(it => {
      const url = safeUrl(it.url);
      const meta = [esc(it.fonte), esc(it.periodicidade), it.atualizado_em ? 'atualizado em ' + esc(it.atualizado_em) : '']
        .filter(Boolean).join(' · ');
      return `<div class="rel-item">
        <div class="rel-ico doc">${it.ok ? '📊' : '⚠️'}</div>
        <div class="rel-info">
          <div class="rel-name">${esc(it.titulo)}</div>
          <div class="rel-meta">${meta}</div>
          <div class="rel-meta" style="margin-top:2px">${esc(it.descricao || '')}</div>
          ${it.destaque ? `<div class="rel-meta" style="margin-top:3px;color:var(--th);font-weight:600">${esc(it.destaque)}</div>` : ''}
          ${!it.ok ? '<div class="rel-meta" style="margin-top:3px;color:#b91c1c">Não foi possível ler a fonte na última verificação; o link continua válido.</div>' : ''}
        </div>
        <div class="rel-dl">${url ? `<a class="rel-dl-btn" href="${esc(url)}" target="_blank" rel="noopener" style="text-decoration:none">Abrir ↗</a>` : ''}</div>
      </div>`;
    }).join('') || '<div class="rel-meta">Nenhum relatório disponível.</div>';
  } catch (e) {
    el.innerHTML = '<div class="rel-meta">Os relatórios oficiais ainda não foram gerados. Eles aparecem após a próxima coleta.</div>';
  }
}

function renderCompleted() {
  const tbody = document.getElementById('completedTbody');
  if (!tbody) return;
  const lista = lerConcluidos();
  const setV  = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  const agora = new Date();
  setV('prcTotal', lista.length);
  setV('prcMes', lista.filter(d => { const x = new Date(d.expira - 30*86400000); return x.getMonth() === agora.getMonth() && x.getFullYear() === agora.getFullYear(); }).length);
  setV('prcExp', lista.filter(d => (d.expira - agora.getTime()) / 86400000 <= 7).length);

  if (!lista.length) {
    tbody.innerHTML = `
      <tr><td colspan="6">
        <div class="prc-empty">
          <div class="prc-empty-ico">✅</div>
          <div class="prc-empty-title">Nenhum prazo concluído ainda</div>
          <div class="prc-empty-sub">Clique no ✓ ao lado de um prazo do dashboard para marcar como concluído. Ele aparece aqui e fica disponível por 30 dias.</div>
        </div>
      </td></tr>`;
    return;
  }
  tbody.innerHTML = lista.map(d => {
    const expSoon = (d.expira - agora.getTime()) / 86400000 <= 7;
    return `
      <tr>
        <td class="td-title">${esc(d.title)}</td>
        <td class="td-src">Prazo ${esc(d.prazo || '—')}</td>
        <td class="td-date">${esc(d.dateStr)}</td>
        <td style="font-size:11.5px;color:var(--navyL);font-weight:600">${esc(d.usuario || '—')}</td>
        <td><span class="${expSoon ? 'prc-exp-warn' : 'completed-badge'}">${esc(new Date(d.expira).toLocaleDateString('pt-BR'))}</span></td>
        <td class="td-act"><button class="row-btn" title="Voltar para prazos ativos" onclick="removerConcluido(${jsArg(d.id)})">↩</button></td>
      </tr>`;
  }).join('');
}

function removerConcluido(id) {
  salvarConcluidos(lerConcluidos().filter(d => String(d.id) !== String(id)));
  renderCompleted(); renderPrazos(); atualizarKpiPublicacoes();
}

// ════════════════════════════════════════════════════════════════════════
// 17b. FONTES MONITORADAS — status vindo do scraper
// ════════════════════════════════════════════════════════════════════════
function renderFontes() {
  const ultima = document.getElementById('fntUltima');
  if (ultima) {
    const coletaEl = document.querySelector('.s-coleta');
    ultima.textContent = coletaEl ? coletaEl.textContent : '—';
  }
  const st = (window.RADAR && RADAR.fontes_status) || {};
  const grupo = nome => {
    if (/^(DOU|DOE-AM)/.test(nome)) return 'fntFederais';
    if (/^(ANEEL|ANP|MME|IBAMA|ANA|CCEE|ONS)/.test(nome)) return 'fntFederais';
    if (/^(Petrobras|TAG|AmE|Cigás)/.test(nome)) return 'fntSetor';
    return 'fntEstadual';
  };
  const icone = nome => ({DOU:'📰','DOE-AM':'📰',ANEEL:'⚡',ANP:'🛢️',MME:'🏛️',IBAMA:'🌳',ANA:'💧',CCEE:'🔌',ONS:'🏗️',
    Petrobras:'🏭',TAG:'🔧',AmE:'⚡','Cigás':'🔥',ARSEPAM:'🏛️',SEMIG:'⛏️','SEFAZ-AM':'💰','Seinfra-AM':'🏗️',
    'Prefeitura Manaus':'🏙️'})[nome.split(' — ')[0]] || '🌐';
  const grupos = {fntFederais: [], fntSetor: [], fntEstadual: []};
  Object.entries(st).forEach(([nome, s]) => grupos[grupo(nome)].push([nome, s]));

  Object.entries(grupos).forEach(([id, fontes]) => {
    const el = document.getElementById(id);
    if (!el) return;
    if (!fontes.length) {
      el.innerHTML = '<div style="padding:14px;color:var(--tm);font-size:12.5px">Estado das fontes indisponível (aguardando a próxima coleta).</div>';
      return;
    }
    el.innerHTML = fontes.map(([nome, s]) => {
      const detalhe = s.ok
        ? `${s.relevantes} relevantes de ${s.itens_lidos} lidos${s.via ? ' · via ' + s.via : ''}`
        : `Falha: ${s.erro || 'sem resposta'}`;
      const ultimaOk = s.ok ? 'OK' : (s.ultima_ok ? 'Último sucesso ' + s.ultima_ok : 'Sem sucesso registrado');
      return `
      <div class="fnt-row" title="${esc(detalhe)}">
        <div class="fnt-ico">${esc(icone(nome))}</div>
        <div class="fnt-info">
          <div class="fnt-nome">${esc(nome)}${s.critica ? ' <span style="font-size:10px;color:var(--tm)">(essencial)</span>' : ''}</div>
          <div class="fnt-url" style="${s.ok ? '' : 'color:#b91c1c'}">${esc(detalhe.substring(0, 160))}</div>
        </div>
        <div class="fnt-status">
          <span class="fnt-last">${esc(ultimaOk)}</span>
          <div class="fnt-dot ${s.ok ? 'ok' : 'err'}" style="${s.ok ? '' : 'background:#dc2626'}"></div>
        </div>
      </div>`;
    }).join('');
  });
}


// ════════════════════════════════════════════════════════════════════════
// 18. BUSCA GLOBAL
// ════════════════════════════════════════════════════════════════════════
function globalSearch(val){
  if(!val.trim()){renderPub('todos');return;}
  const q=val.toLowerCase();
  const filtered=PUBLICACOES.filter(p=>p.titulo.toLowerCase().includes(q)||p.orgao.toLowerCase().includes(q)||p.tema.toLowerCase().includes(q));
  const tbody=document.getElementById('pubTbody');
  if(tbody&&document.getElementById('pg-pub').classList.contains('act')){renderPubData(filtered);}
}
function renderPubData(data){
  const tbody=document.getElementById('pubTbody');
  const imp={critico:'crit',alto:'alto',medio:'med',baixo:'low'};const lbl={critico:'Crítico',alto:'Alto',medio:'Médio',baixo:'Baixo'};
  tbody.innerHTML=data.map(p=>`<tr><td class="td-title">${esc(p.titulo)}</td><td class="td-src">${esc(p.orgao)}</td><td>${esc(p.tema)}</td><td class="td-date">${esc(p.data)}</td><td><span class="bdg ${imp[p.impacto]}">${lbl[p.impacto]}</span></td><td class="td-act"><button class="row-btn" onclick="openPubModal(${PUBLICACOES.indexOf(p)})">👁</button><button class="row-btn">⬇</button></td></tr>`).join('');
}

// ════════════════════════════════════════════════════════════════════════
// 18b. GRÁFICOS (Chart.js)
// ════════════════════════════════════════════════════════════════════════
let barInst=null,donutInst=null;

function getBarData(){
  const counts={};
  PUBLICACOES.forEach(p=>{counts[p.orgao]=(counts[p.orgao]||0)+1;});
  const sorted=Object.entries(counts).sort((a,b)=>b[1]-a[1]);
  return{labels:sorted.map(e=>e[0]),values:sorted.map(e=>e[1])};
}

const BAR_LABELS=[];const BAR_VALUES=[];
function renderCharts(){
  if(barInst)barInst.destroy();if(donutInst)donutInst.destroy();
  const gridColor=dark?'rgba(255,255,255,.06)':'#f1f5f9';
  const tickColor=dark?'#4a6080':'#94a3b8';
  const barBg=dark?'#2563c4':'#1a3a6e';const barHov=dark?'#38bdf8':'#2563c4';
  const bc=document.getElementById('barChart');const dc=document.getElementById('donutChart');
  if(!bc||!dc)return;
  barInst=new Chart(bc.getContext('2d'),{
    type:'bar',
    data:(()=>{const d=getBarData();return{labels:d.labels,datasets:[{data:d.values,backgroundColor:barBg,hoverBackgroundColor:barHov,borderRadius:7,barPercentage:.58}]};})(),
    options:{
      plugins:{legend:{display:false},tooltip:{callbacks:{label:c=>` ${c.parsed.y} publicações`}}},
      scales:{y:{beginAtZero:true,min:0,suggestedMax:10,grid:{color:gridColor},ticks:{color:tickColor,font:{family:'Outfit',size:11},stepSize:1,precision:0}},x:{grid:{display:false},ticks:{color:tickColor,font:{family:'Outfit',size:10},maxRotation:35,minRotation:35}}},
      onClick:(evt,elements)=>{
        if(elements.length>0){
          const idx=elements[0].index;
          const orgao=BAR_LABELS[idx];
          showBarPopup(evt,orgao);
        }
      }
    }
  });
  donutInst=new Chart(dc.getContext('2d'),{
    type:'doughnut',
    data:(()=>{const imp={critico:0,alto:0,medio:0,baixo:0};PUBLICACOES.forEach(p=>{if(imp[p.impacto]!==undefined)imp[p.impacto]++;});const total=Object.values(imp).reduce((a,b)=>a+b,0)||1;return{labels:['Crítico','Alto','Médio','Baixo'],datasets:[{data:[Math.round(imp.critico/total*100),Math.round(imp.alto/total*100),Math.round(imp.medio/total*100),Math.round(imp.baixo/total*100)],backgroundColor:['#dc2626','#ea580c','#ca8a04','#16a34a'],borderWidth:4,borderColor:dark?'#162236':'#ffffff',hoverOffset:7}]};})(),
    options:{cutout:'67%',plugins:{legend:{display:false},tooltip:{callbacks:{label:c=>` ${c.label}: ${c.parsed}%`}}}}
  });
  const imp2={critico:0,alto:0,medio:0,baixo:0};
  PUBLICACOES.forEach(p=>{if(imp2[p.impacto]!==undefined)imp2[p.impacto]++;});
  const tot2=Object.values(imp2).reduce((a,b)=>a+b,0)||1;
  const pct=v=>Math.round(v/tot2*100);
  const elLg=id=>document.getElementById(id);
  if(elLg('lgCrit'))elLg('lgCrit').textContent=`Crítico (${pct(imp2.critico)}%)`;
  if(elLg('lgAlto'))elLg('lgAlto').textContent=`Alto (${pct(imp2.alto)}%)`;
  if(elLg('lgMed'))elLg('lgMed').textContent=`Médio (${pct(imp2.medio)}%)`;
  if(elLg('lgBaixo'))elLg('lgBaixo').textContent=`Baixo (${pct(imp2.baixo)}%)`;
}
window.addEventListener('load',renderCharts);

// ════════════════════════════════════════════════════════════════════════
// 19. FILTRO POR ÓRGÃO (página Publicações)
// ════════════════════════════════════════════════════════════════════════
let orgaosSelecionados = new Set();

function toggleOrgaoDropdown() {
  const dd  = document.getElementById('orgaoDropdown');
  const btn = document.getElementById('orgaoFilterBtn');
  const isOpen = dd.classList.contains('show');
  if (isOpen) {
    dd.classList.remove('show');
    btn.classList.remove('open');
  } else {
    popularOrgaoDropdown();
    dd.classList.add('show');
    btn.classList.add('open');
  }
}

function popularOrgaoDropdown() {
  const lista = document.getElementById('orgaoDropdownList');
  // Conta publicações por órgão
  const contagem = {};
  PUBLICACOES.forEach(p => {
    contagem[p.orgao] = (contagem[p.orgao] || 0) + 1;
  });
  const orgaos = Object.entries(contagem).sort((a, b) => b[1] - a[1]);

  lista.innerHTML = orgaos.map(([orgao, cnt]) => `
    <div class="orgao-dd-item" onclick="toggleOrgao(${jsArg(orgao)},this)">
      <input type="checkbox" id="chk_${esc(orgao.replace(/\W/g,'_'))}"
        ${orgaosSelecionados.has(orgao) ? 'checked' : ''}
        onclick="event.stopPropagation();toggleOrgao(${jsArg(orgao)},this.closest('.orgao-dd-item'))"/>
      <label for="chk_${esc(orgao.replace(/\W/g,'_'))}">${esc(orgao)}</label>
      <span class="orgao-dd-count">${esc(cnt)}</span>
    </div>`).join('');
}

function toggleOrgao(orgao, itemEl) {
  const chk = itemEl.querySelector('input[type=checkbox]');
  if (orgaosSelecionados.has(orgao)) {
    orgaosSelecionados.delete(orgao);
    if (chk) chk.checked = false;
  } else {
    orgaosSelecionados.add(orgao);
    if (chk) chk.checked = true;
  }
  atualizarBadgeOrgao();
  aplicarFiltroOrgao();
}

function atualizarBadgeOrgao() {
  const badge = document.getElementById('orgaoFilterBadge');
  const btn   = document.getElementById('orgaoFilterBtn');
  const count = orgaosSelecionados.size;
  if (count > 0) {
    badge.textContent = count;
    badge.style.display = 'inline';
    btn.classList.add('ativo');
  } else {
    badge.style.display = 'none';
    btn.classList.remove('ativo');
  }
}

function aplicarFiltroOrgao() {
  let dados = PUBLICACOES;
  // Respeita filtro de tag (Crítico, Gás, etc.) ativo
  const tagAtiva = document.querySelector('#pubFilters .f-btn.act');
  const tag = tagAtiva ? tagAtiva.dataset.filter : 'todos';
  if (tag !== 'todos') {
    dados = dados.filter(p => p.tags && p.tags.includes(tag));
  }
  // Aplica filtro de órgão
  if (orgaosSelecionados.size > 0) {
    dados = dados.filter(p => orgaosSelecionados.has(p.orgao));
  }
  renderPubData(dados);
}

function limparFiltroOrgao() {
  orgaosSelecionados.clear();
  atualizarBadgeOrgao();
  popularOrgaoDropdown();
  aplicarFiltroOrgao();
}

// Fecha o dropdown ao clicar fora
document.addEventListener('click', e => {
  const wrap = document.getElementById('orgaoFilterWrap');
  if (wrap && !wrap.contains(e.target)) {
    document.getElementById('orgaoDropdown')?.classList.remove('show');
    document.getElementById('orgaoFilterBtn')?.classList.remove('open');
  }
});

const _filterPubOriginal = filterPub;
filterPub = function(btn, filter) {
  _filterPubOriginal(btn, filter);
  if (orgaosSelecionados.size > 0) {
    aplicarFiltroOrgao();
  }
};

// ════════════════════════════════════════════════════════════════════════
// 20. EXPORTAR CSV
// ════════════════════════════════════════════════════════════════════════
// Evita injeção de fórmula no Excel/Sheets: célula que começa com = + - @ (ou tab/CR)
// recebe um apóstrofo na frente e é tratada como texto.
function celulaCSV(v){
  const s = String(v ?? '');
  return /^[=+\-@\t\r]/.test(s) ? "'" + s : s;
}
function exportarCSV() {
  const dados = orgaosSelecionados.size > 0
    ? PUBLICACOES.filter(p => orgaosSelecionados.has(p.orgao))
    : PUBLICACOES;
  const header = ['Título','Órgão','Tema','Data','Impacto','URL'];
  const linhas = dados.map(p =>
    [p.titulo, p.orgao, p.tema, p.data, p.impacto, p.url]
      .map(v => `"${celulaCSV(v).replace(/"/g,'""')}"`)
      .join(',')
  );
  const csv = [header.join(','), ...linhas].join('\n');
  const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8;' });
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement('a');
  a.href     = url;
  a.download = `cea-radar-publicacoes-${new Date().toLocaleDateString('pt-BR').replace(/\//g,'-')}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

// ════════════════════════════════════════════════════════════════════════
// 21. POPUP DO GRÁFICO DE BARRAS
// ════════════════════════════════════════════════════════════════════════
function showBarPopup(evt,orgao){
  const popup=document.getElementById('barPopup');
  const pubs=ORGAO_PUBS[orgao]||[];
  document.getElementById('barPopupTitle').textContent=`${orgao} — ${pubs.length} publicação${pubs.length!==1?'ões':''}`;
  const list=document.getElementById('barPopupList');
  const imp={critico:'crit',alto:'alto',medio:'med',baixo:'low'};const lbl={critico:'Crítico',alto:'Alto',medio:'Médio',baixo:'Baixo'};
  if(pubs.length===0){list.innerHTML='<div style="padding:20px;text-align:center;color:var(--tm);font-size:12px">Sem publicações detalhadas para este órgão.</div>';}
  else{
    list.innerHTML=pubs.map(p=>`<div class="bp-item" onclick="openPubModal(${PUBLICACOES.indexOf(p)});closeBarPopup()"><div class="bp-item-title">${esc(p.titulo)}</div><div class="bp-item-meta"><span class="a-src">${esc(p.orgao)}</span><span class="bdg ${imp[p.impacto]}">${lbl[p.impacto]}</span><span>${esc(p.data)}</span></div></div>`).join('');
  }
  // position near click
  const chart=document.getElementById('barChart').getBoundingClientRect();
  popup.style.left=Math.min(evt.native.clientX,window.innerWidth-400)+'px';
  popup.style.top=(evt.native.clientY+10)+'px';
  popup.classList.add('show');
}
function closeBarPopup(){document.getElementById('barPopup').classList.remove('show');}
document.addEventListener('click',e=>{
  const popup=document.getElementById('barPopup');const bc=document.getElementById('barChart');
  if(popup.classList.contains('show')&&!popup.contains(e.target)&&!bc.contains(e.target)){closeBarPopup();}
});

// ════════════════════════════════════════════════════════════════════════
// 22. INÍCIO — desenha a página de prazos concluídos
// ════════════════════════════════════════════════════════════════════════
renderCompleted();
