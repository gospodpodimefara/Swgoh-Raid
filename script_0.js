/* ---------- test data (no longer used by scan(); kept for reference) ----------
   league   = GAC league, drives the player icon outline colour
   icon     = player icon image URL   (none yet -> square stays empty)
   portrait = full portrait image URL (none yet -> right side stays empty) */
const MOCK = {
  '111111111': { name: 'Nova Kestrel', title: 'Grand Commander', league: 'KYBER',    icon: null, portrait: null, guild: { name: 'Iron Vanguard', members: 48, icon: 0 } },
  '222222222': { name: 'Rex Halcyon',  title: 'Fleet Admiral',   league: 'AURODIUM', icon: null, portrait: null, guild: { name: 'Echo Base Syndicate', members: 50, icon: 1 } }
};
const LEAGUES = {
  CARBONITE: { label: 'Carbonite', color: '#9aa3ad' },
  BRONZIUM:  { label: 'Bronzium',  color: '#cd7f32' },
  CHROMIUM:  { label: 'Chromium',  color: '#c9d3df' },
  AURODIUM:  { label: 'Aurodium',  color: '#f2c94c' },
  KYBER:     { label: 'Kyber',     color: '#58e6ff' }
};
const GUILD_ICONS = [
  '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M32 6 54 14v18c0 14-9 22-22 27C19 54 10 46 10 32V14z"/><path d="M22 30l10 8 10-8M22 21l10 8 10-8"/></svg>',
  '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M32 5 55 18.5v27L32 59 9 45.5v-27z"/><circle cx="32" cy="32" r="9"/><path d="M32 5v18M32 41v18M9 18.5l15.5 9M40.5 36.5 55 45.5"/></svg>'
];
const TICK = '<svg class="tick" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8.5l3.2 3.2L13 4.8"/></svg>';

/* ---------- markup ---------- */
const P = {
  name:    () => `<div class="p-name empty" data-ref="name">Player name</div>`,
  title:   () => `<div class="p-title" data-ref="titleBox"><span data-ref="title">title</span>${TICK}</div>`,
  guild:   () => `<div class="p-guild empty" data-ref="gName">Guild</div>`,
  members: () => `<div class="p-members"><span class="count"><b data-ref="gCount">--</b><i>/50</i></span><span>members</span><span class="meter"><span class="fill" data-ref="gMeter"></span></span></div>`,
  active:  () => `<div class="p-active" data-ref="activeCode" title="Ally code of the selected profile"></div>`,
  field:   () => `<div class="p-field" data-ref="field"><div class="maskwrap"><div class="mask" data-ref="mask" aria-hidden="true"></div><input data-ref="code" type="text" inputmode="numeric" autocomplete="off" spellcheck="false" aria-label="Ally code"></div><button class="scan" data-ref="scan" type="button">SCAN</button></div>`,
  status:  () => `<div class="p-status" data-ref="status" role="status" aria-live="polite"></div>`,
  main:    () => `<button class="tab" data-ref="btnMain" type="button" disabled><span class="lb">Main</span><small>not set</small></button>`,
  alt:     () => `<button class="tab" data-ref="btnAlt" type="button" disabled><span class="lb">Alt</span><small>not set</small></button>`
};
const template = () => `<div class="box main">
  <div class="tabs">${P.main()}${P.alt()}</div>
  <button class="refresh-btn" data-ref="refresh" type="button" aria-label="Refresh current account and raid data" title="Refresh current account and raid data" disabled>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 7v5h-5"/><path d="M20 12a8 8 0 0 0-14.9-4L4 10"/><path d="M4 17v-5h5"/><path d="M4 12a8 8 0 0 0 14.9 4L20 14"/></svg>
  </button>
  <div class="body">
    <div class="portrait" data-ref="portrait" aria-hidden="true"></div>
    <div class="ident">
      <div class="who">
        <div class="avatar empty" data-ref="avatar"><div class="pic" data-ref="avatarPic"></div><div class="frame" data-ref="avatarFrame"></div></div>
        <div class="who-t">${P.name()}${P.title()}</div>
      </div>
      <div class="rule"></div>
      <div class="guild">
        <div class="g-icon" data-ref="gIcon"></div>
        <div class="g-t">${P.guild()}${P.members()}</div>
      </div>
    </div>
    <div class="ctl">${P.active()}${P.field()}${P.status()}</div>
  </div>
</div>
<div class="box sub strip">
  <button class="raid-btn" data-ref="raidBtn" type="button" disabled>RAID READINESS</button>
  <div class="strip-note" data-ref="raidNote"></div>
</div>
<div class="box sub raidbox" data-ref="raidBox" hidden></div>
<aside class="altpanel" data-ref="altPanel" hidden aria-label="Alternative teams"></aside>
<div class="strategy-layer" data-ref="strategyLayer" hidden aria-hidden="true"></div>`;

/* ---------- state ---------- */
const ACCOUNT_STATE_KEY = 'raid-hub-saved-accounts-v1';
function normaliseSavedAccount(account) {
  if (!account || !/^\d{9}$/.test(String(account.code || ''))) return null;
  const guild = account.guild && typeof account.guild === 'object' ? account.guild : {};
  return {
    code: String(account.code),
    name: String(account.name || 'Unknown'),
    title: String(account.title || 'No title'),
    league: account.league || null,
    icon: account.icon || null,
    portrait: account.portrait || null,
    guild: {
      name: String(guild.name || 'No guild'),
      members: Number.isFinite(Number(guild.members)) ? Number(guild.members) : 0,
      icon: Number.isInteger(guild.icon) ? guild.icon : 0,
      iconUrl: guild.iconUrl || null
    }
  };
}
function loadSavedAccountState() {
  try {
    const saved = JSON.parse(localStorage.getItem(ACCOUNT_STATE_KEY) || '{}');
    const accounts = {
      main: normaliseSavedAccount(saved.accounts && saved.accounts.main),
      alt: normaliseSavedAccount(saved.accounts && saved.accounts.alt)
    };
    const active = saved.active && accounts[saved.active] ? saved.active : (accounts.main ? 'main' : accounts.alt ? 'alt' : null);
    return { accounts, active };
  } catch (_) {
    return { accounts: { main: null, alt: null }, active: null };
  }
}
const restoredAccountState = loadSavedAccountState();
function saveAccountState() {
  try {
    localStorage.setItem(ACCOUNT_STATE_KEY, JSON.stringify({ accounts: state.accounts, active: state.active }));
  } catch (error) {
    console.warn('[Raid Hub] Could not persist saved accounts in this browser:', error);
  }
}
const state = {
  code: '', preview: null,
  accounts: restoredAccountState.accounts,
  active: restoredAccountState.active,
  busy: false, refreshing: false,
  status: { msg: '', kind: '' }
};
let refs = {};
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const fmtCode = d => `${d.slice(0,3)}-${d.slice(3,6)}-${d.slice(6,9)}`;
const shownProfile = () => state.preview || state.accounts[state.active] || null;

function mount() {
  const rootEl = document.getElementById('mount');
  rootEl.innerHTML = template();
  rootEl.querySelectorAll('[data-ref]').forEach(el => { refs[el.dataset.ref] = el; });
  refs.box = rootEl.querySelector('.box');
  refs.code.addEventListener('input', onInput);
  ['focus', 'click', 'select', 'mouseup'].forEach(ev => refs.code.addEventListener(ev, () => setTimeout(caretEnd, 0)));
  refs.code.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); scan(); }
    if (e.key === 'ArrowLeft' || e.key === 'Home') e.preventDefault();
  });
  refs.scan.addEventListener('click', scan);
  refs.btnMain.addEventListener('click', () => onRole('main'));
  refs.btnAlt.addEventListener('click', () => onRole('alt'));
  refs.refresh.addEventListener('click', refreshActiveAccount);
  refs.raidBtn.addEventListener('click', onRaidBtn);
  refs.raidBox.addEventListener('click', e => {
    const b = e.target.closest('[data-eff]'); if (b) { setEffort(b.dataset.eff); return; }
    const launch = e.target.closest('[data-strategy]');
    if (launch) { openStrategy(launch.dataset.strategy, launch.dataset.strategySolo || null); return; }
    const a = e.target.closest('[data-alt]'); if (a) openAlt(a.dataset.alt);
  });
  refs.altPanel.addEventListener('click', e => {
    if (e.target.closest('[data-alt-x]')) { raid.alt = null; renderAlt(); return; }
    const t = e.target.closest('[data-pick]'); if (t) pickAlt(t.dataset.pick);
  });
  refs.altPanel.addEventListener('keydown', e => {
    const t = e.target.closest && e.target.closest('[data-pick]');
    if (t && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pickAlt(t.dataset.pick); }
  });
  refs.strategyLayer.addEventListener('click', e => {
    if (e.target.closest('[data-strategy-close]')) { closeStrategy(); return; }
    if (e.target.closest('[data-strategy-alt-toggle]')) { if (strategy.altOpen) closeStrategyAlternatives(); else openStrategyAlternatives(); return; }
    if (e.target.closest('[data-strategy-alt-close]')) { closeStrategyAlternatives(); return; }
    const choice = e.target.closest('[data-strategy-pick]');
    if (choice) { pickStrategyTeam(choice.dataset.strategyTeam, choice.dataset.strategyPick); return; }
  });
  refs.strategyLayer.addEventListener('keydown', e => {
    const choice = e.target.closest && e.target.closest('[data-strategy-pick]');
    if (choice && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pickStrategyTeam(choice.dataset.strategyTeam, choice.dataset.strategyPick); }
  });
  refs.strategyLayer.addEventListener('toggle', e => {
    const d = e.target;
    if (!d || !d.matches || !d.matches('details[data-strategy-faction]')) return;
    if (d.open) strategy.expandedFactions.add(d.dataset.strategyFaction);
    else strategy.expandedFactions.delete(d.dataset.strategyFaction);
  }, true);
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (strategy.open) { closeStrategy(); return; }
    if (raid.alt) { raid.alt = null; renderAlt(); }
  });
  update();
  refs.code.focus();
}

/* ---------- ally code input ---------- */
function caretEnd() { const n = refs.code.value.length; try { refs.code.setSelectionRange(n, n); } catch (e) {} }
function onInput() {
  const clean = refs.code.value.replace(/\D/g, '').slice(0, 9);   // also accepts pasted "123-456-789"
  if (clean !== refs.code.value) refs.code.value = clean;
  caretEnd();
  if (clean === state.code) return;
  state.code = clean;
  state.preview = null;            // any edit invalidates the previous scan result
  setStatus('');
  update();
}
/* 000-000-000 with typed digits replacing the zeros left to right */
function codeHTML(d, withCaret) {
  let html = '';
  for (let i = 0; i < 9; i++) {
    if (i && i % 3 === 0) html += '<span class="sep">-</span>';
    const typed = i < d.length;
    html += `<span class="d ${typed ? 'typed' : 'ghost'}${withCaret && i === d.length ? ' caret' : ''}">${typed ? d[i] : '0'}</span>`;
  }
  if (withCaret && d.length === 9) html += '<span class="d end"></span>';
  return html;
}
function renderMask() { refs.mask.innerHTML = codeHTML(state.code, true); }
function renderActive() {
  const p = state.accounts[state.active] || null;   // only the saved, currently active account, never a search result
  refs.activeCode.innerHTML = codeHTML(p ? p.code : '', false);
}

/* ---------- status / shake ---------- */
function setStatus(msg, kind) { state.status = { msg: msg || '', kind: kind || '' }; renderStatus(); }
function renderStatus() { refs.status.textContent = state.status.msg; refs.status.dataset.kind = state.status.kind; }
function shake() { refs.field.classList.remove('shake'); void refs.field.offsetWidth; refs.field.classList.add('shake'); }

/* ---------- scan (real lookup through our Python server -> comlink) ---------- */
async function scan() {
  if (state.busy || state.refreshing) return;
  const code = state.code;
  if (code.length < 9) { setStatus('Enter all 9 digits of the ally code.', 'err'); shake(); return; }
  state.busy = true; setStatus('Scanning...'); update();
  let hit = null, problem = '';
  try {
    const res = await fetch(`/api/player/${code}`);
    if (res.ok) hit = await res.json();
    else if (res.status !== 404) problem = (await res.json().catch(() => ({}))).error || `Server error (${res.status}).`;
  } catch (e) { problem = 'Could not reach the server. Is app.py running?'; }
  state.busy = false;
  if (state.code !== code) { update(); return; }   // code was edited while scanning
  if (hit) { state.preview = { ...hit, code }; setStatus(`Player found: ${hit.name}${hit.league ? '' : ' (league not detected)'}. Choose Main or Alt.`, 'ok'); }
  else { state.preview = null; setStatus(problem || `No player found for ${fmtCode(code)}.`, 'err'); shake(); }
  update();
}

/* ---------- Main / Alt tabs ----------
   scan result waiting -> clicking a tab saves that player there, then the 9 typed digits are cleared
   no scan result      -> a saved tab switches to that account; an unsaved tab is inert */
function onRole(role) {
  const acc = state.accounts[role];
  if (state.preview) {
    const p = state.preview, other = role === 'main' ? 'alt' : 'main';
    if (state.accounts[other] && state.accounts[other].code === p.code) { setStatus(`That account is already set as ${cap(other)}.`, 'err'); shake(); return; }
    state.accounts[role] = normaliseSavedAccount(p); state.active = role; state.preview = null;
    state.code = ''; refs.code.value = '';
    saveAccountState();
    setStatus(`${cap(role)} account set: ${p.name}`, 'ok');
    refs.code.focus();
  } else if (acc && state.active !== role) {
    state.active = role;
    saveAccountState();
    setStatus(`Switched to ${cap(role)}: ${acc.name}`, 'ok');
  } else return;
  update();
}

async function refreshActiveAccount() {
  if (state.refreshing || state.busy) return;
  const role = state.active;
  const account = role && state.accounts[role];
  if (!account) return;

  const code = account.code;
  state.refreshing = true;
  setStatus(`Updating ${cap(role)} account and raid data...`, '');
  renderRoles();
  try {
    const raidQuery = RAID_NAMES.map(name => 'n=' + encodeURIComponent(name)).join('&');
    const [playerResponse, raidResponse] = await Promise.all([
      fetch(`/api/player/${code}?refresh=1`),
      fetch(`/api/raid/${code}?${raidQuery}&refresh=1`)
    ]);
    const playerBody = await playerResponse.json().catch(() => ({}));
    if (!playerResponse.ok) throw new Error(playerBody.error || `Account refresh failed (${playerResponse.status}).`);

    const refreshedProfile = normaliseSavedAccount({ ...playerBody, code });
    state.accounts[role] = refreshedProfile;
    saveAccountState();

    let raidProblem = '';
    if (raidResponse.ok) {
      const refreshedRaid = await raidResponse.json().catch(() => null);
      if (!refreshedRaid) {
        raidProblem = 'Raid data returned an invalid response.';
      } else if (state.active === role && state.accounts[role] && state.accounts[role].code === code) {
        if (raid.code === code || raid.open) {
          raid.data = refreshedRaid;
          raid.code = code;
          raid.failed = null;
          raid.error = '';
          raid.loading = false;
          raid.key = '';
          raid.view = null;
          resetRaidViewCache();
        }
      }
    } else {
      const raidBody = await raidResponse.json().catch(() => ({}));
      raidProblem = raidBody.error || `Raid refresh failed (${raidResponse.status}).`;
    }

    if (state.preview && state.preview.code === code) state.preview = refreshedProfile;
    setStatus(raidProblem ? `Account updated; raid data could not be refreshed: ${raidProblem}` : `${cap(role)} account and raid data updated.`, raidProblem ? 'err' : 'ok');
  } catch (error) {
    setStatus(error.message || 'Account refresh failed.', 'err');
  } finally {
    state.refreshing = false;
    update();
  }
}

/* ---------- images that fade in once loaded (player icon, portrait) ---------- */
const BAD_IMG = new Set();
function setImg(host, url, onFail) {
  const cur = host.querySelector('img');
  host._want = url || null;
  if (!url) { if (cur) host.innerHTML = ''; return; }
  if (BAD_IMG.has(url)) { if (cur) host.innerHTML = ''; if (onFail) onFail(); return; }
  if (cur && cur.dataset.src === url) return;
  host.innerHTML = '';
  const img = new Image();
  img.alt = ''; img.dataset.src = url;
  img.onload = () => { if (host._want !== url) return; host.appendChild(img); requestAnimationFrame(() => img.classList.add('show')); };
  img.onerror = () => { BAD_IMG.add(url); if (host._want === url && onFail) onFail(); };
  img.src = url;
}

/* ---------- render ---------- */
function renderHeader() {
  const shown = shownProfile();
  if (shown) {
    const lg = LEAGUES[String(shown.league || '').toUpperCase()];
    refs.name.textContent = shown.name; refs.name.classList.remove('empty');
    refs.title.textContent = shown.title; refs.titleBox.classList.add('has');
    refs.avatar.classList.remove('empty');
    refs.avatar.title = lg ? `GAC league: ${lg.label}` : '';
    refs.box.style.setProperty('--rank', lg ? lg.color : 'var(--ghost)');
    setImg(refs.avatarPic, shown.icon);
    const frameUrl = shown.league ? `leagues/${String(shown.league).toLowerCase()}.png` : null;   // leagues/kyber.png etc.
    refs.avatar.classList.toggle('framed', !!frameUrl && !BAD_IMG.has(frameUrl));
    setImg(refs.avatarFrame, frameUrl, () => refs.avatar.classList.remove('framed'));
    setImg(refs.portrait, shown.portrait);
    refs.gName.textContent = shown.guild.name; refs.gName.classList.remove('empty');
    const gFallback = GUILD_ICONS[shown.guild.icon] || '';
    if (shown.guild.iconUrl) setImg(refs.gIcon, shown.guild.iconUrl, () => { refs.gIcon.innerHTML = gFallback; });
    else { setImg(refs.gIcon, null); refs.gIcon.innerHTML = gFallback; }
    refs.gCount.textContent = shown.guild.members;
    refs.gMeter.style.width = Math.min(100, shown.guild.members / 50 * 100) + '%';
    const acc = state.accounts[state.active];
    refs.titleBox.classList.toggle('verified', !!(acc && acc.code === shown.code));
  } else {
    refs.name.textContent = 'Player name'; refs.name.classList.add('empty');
    refs.title.textContent = 'title'; refs.titleBox.classList.remove('has', 'verified');
    refs.avatar.classList.add('empty'); refs.avatar.title = '';
    refs.box.style.removeProperty('--rank');
    setImg(refs.avatarPic, null); setImg(refs.avatarFrame, null); refs.avatar.classList.remove('framed'); setImg(refs.portrait, null);
    refs.gName.textContent = 'Guild'; refs.gName.classList.add('empty');
    setImg(refs.gIcon, null); refs.gIcon.innerHTML = '';
    refs.gCount.textContent = '--'; refs.gMeter.style.width = '0';
  }
}
function renderRoles() {
  [['main', refs.btnMain], ['alt', refs.btnAlt]].forEach(([role, btn]) => {
    const acc = state.accounts[role];
    const idle = !state.busy && !state.refreshing;
    const assign = idle && !!state.preview;
    const switchable = idle && !state.preview && !!acc && state.active !== role;
    const cur = !state.preview && !!acc && state.active === role;
    btn.disabled = !(assign || switchable || cur);
    btn.classList.toggle('assign', assign);
    btn.classList.toggle('fresh', assign && !acc);        // nothing saved here yet: flash brighter
    btn.classList.toggle('switchable', switchable);
    btn.classList.toggle('cur', cur);
    btn.classList.toggle('on', !!acc && state.active === role);
    btn.querySelector('small').textContent = acc ? acc.name : 'not set';
    btn.title = assign ? `Save ${state.preview.name} as ${cap(role)}` : switchable ? `Switch to ${cap(role)}: ${acc.name}` : acc ? `${cap(role)}: ${acc.name}` : `${cap(role)}: not set`;
  });
  refs.scan.classList.toggle('busy', state.busy);
  refs.scan.disabled = state.busy || state.refreshing;
  refs.scan.textContent = state.busy ? 'SCANNING' : 'SCAN';
  const activeAccount = state.accounts[state.active];
  refs.refresh.disabled = !activeAccount || state.refreshing || state.busy;
  refs.refresh.classList.toggle('is-refreshing', !!state.refreshing);
  refs.refresh.title = activeAccount ? `Refresh ${cap(state.active)} account and raid data` : 'Save an account before refreshing';
  refs.refresh.setAttribute('aria-busy', state.refreshing ? 'true' : 'false');
}
function update() { renderMask(); renderActive(); renderHeader(); renderRoles(); renderStatus(); renderRaid(); }


/* =====================================================================
   RAID READINESS
   ===================================================================== */
const MAX_TIER = 7;
/* Tier requirements: 0 = 4 stars (any gear), 1 = gear 12, 2+ = relic level from RELIC_REQ. */
const RELIC_REQ = { 2: 2, 3: 4, 4: 6, 5: 8, 6: 9, 7: 10 };
const relicFor = t => RELIC_REQ[t];
/* Badge text: mult = multiplier shown as "x1", pts = max points per attempt. */
const TIER_INFO = [
  { mult: 1,   pts: 300000 },
  { mult: 1.5, pts: 450000 },
  { mult: 2,   pts: 600000 },
  { mult: 3,   pts: 900000 },
  { mult: 4,   pts: 1200000 },
  { mult: 6,   pts: 1800000 },
  { mult: 9,   pts: 2700000 },
  { mult: 12,  pts: 3600000 }
];
/* leaders = who can lead (first is preferred); core = preferred members; alts = fallbacks, in order of preference.
   The preferred five = leaders[0] + first 4 of (core + alts). Any five with a valid leader may be fielded if it reaches a higher tier. */
const RAID_TEAMS = [
  { id: 'sith', side: 'ds', name: 'Sith', leaders: ['Darth Jar Jar'], core: ['The Ronin', 'Yoda (Dark Side Vision)', "Darth Vader (Duel's End)", 'Inquisitor Barriss'], alts: ['Maul (Hate-Fueled)'] },
  { id: 'rebels', side: 'ls', name: 'Rebels', leaders: ['Stormtrooper Luke', 'Cassian Andor (Undercover)'], core: ['Kleya Marki', 'Vel Sartha', 'Cinta Kaz', 'Starkiller (Luke Concept)'], alts: [] },
  { id: 'bh', side: 'ds', name: 'Bunny Hunters', leaders: ['IG-90'], core: ['Asajj Ventress (Dark Disciple)', '4-LOM', 'Zuckuss', 'Jaxxon'], alts: ['Mercenary Guard Droid (B1)'] },
  { id: 'isb', side: 'ds', name: 'ISB & Empire', leaders: ['Major Partagaz'], core: ['Dedra Meero', 'KX Security Droid', 'Snowtrooper Commander'], alts: ['Stormtrooper (Concept)', 'Maul (Hate-Fueled)'] },
  { id: 'glnr', side: 'ls', name: 'New Republic: Mando', only: 'high', leaders: ['The Mandalorian and Grogu'], core: ['Zeb Orrelios (New Republic Pilot)', 'Grogu & Anzellans', 'Mara Jade Skywalker', 'Yoda & Chewie'], alts: [] },
  { id: 'carson', side: 'ls', name: 'New Republic: Carson', leaders: ['Captain Carson Teva'], alts: [],
    by: { low:  { core: ['Zeb Orrelios (New Republic Pilot)', 'Grogu & Anzellans', 'R5-D4', 'Rotta the Hutt'] },
          high: { core: ['R5-D4', 'Rotta the Hutt', 'Colonel Ward', 'Adelphi Ranger'] } } }
];

/* ---- alternative teams (side panel) ------------------------------------------------------------
   Per raid team id: ordered list, first = BEST. members[0] is the leader. {any:'text'} = a free slot, any spare unit.
   minTier / maxTier = tiers the comp is good for. need = lowest member tier that counts as ready (default 0).
   tag = small extra badge. note = free text. Add / reorder comps here. */
const NR_POOL = ['Zeb Orrelios (New Republic Pilot)', 'Grogu & Anzellans', 'Mara Jade Skywalker', 'Yoda & Chewie', 'R5-D4', 'Rotta the Hutt', 'Colonel Ward', 'Adelphi Ranger', 'Captain Carson Teva'];
const ST = 'Stormtrooper Luke', CAS = 'Cassian Andor (Undercover)', KLE = 'Kleya Marki', VEL = 'Vel Sartha', CIN = 'Cinta Kaz', SK = 'Starkiller (Luke Concept)';
const GRO = 'Grogu & Anzellans', ZEB = 'Zeb Orrelios (New Republic Pilot)', R5 = 'R5-D4', ROT = 'Rotta the Hutt', ADE = 'Adelphi Ranger', COL = 'Colonel Ward', CAR = 'Captain Carson Teva';
const MAUL = 'Maul (Hate-Fueled)', STC = 'Stormtrooper (Concept)', CMD = 'Snowtrooper Commander', PAR = 'Major Partagaz', DED = 'Dedra Meero', KX = 'KX Security Droid';
const ALT_TEAMS = {
  rebels: [
    { name: 'Cassian lead', members: [CAS, KLE, VEL, CIN, SK], best: true },
    { name: 'Stormtrooper lead', members: [ST, KLE, VEL, CIN, CAS] },
    { name: 'Cassian lead + Stormtrooper', members: [CAS, KLE, VEL, CIN, ST] },
    { name: 'Stormtrooper lead + Starkiller', members: [ST, KLE, VEL, CAS, SK], minTier: 6, tag: 'Best at T6/T7', note: 'Best comp at Tier 6/7 only. Does not work below Tier 6.' }
  ],
  sith: [
    { name: 'Full team', members: ['Darth Jar Jar', 'The Ronin', 'Yoda (Dark Side Vision)', "Darth Vader (Duel's End)", 'Inquisitor Barriss'], note: 'The intended team. Anything above Tier 1 needs all five.' },
    { name: '3-man + any 2', members: ['Darth Jar Jar', 'The Ronin', 'Yoda (Dark Side Vision)', { any: 'Any spare' }, { any: 'Any spare' }], need: 1, maxTier: 1, lowTier: true, note: 'Tier 0–1 only. Any 2 leftover units can fill the last slots and still win.' },
    { name: '3-man', members: ['Darth Jar Jar', 'The Ronin', 'Yoda (Dark Side Vision)'], need: 2, maxTier: 0, lowTier: true, note: 'Tier 0 only. These three can run it alone with nobody else if they are at relics.' },
    { name: "Solo Darth Vader (Duel's End)", members: ["Darth Vader (Duel's End)"], maxTier: 0, gearRequirements: { "Darth Vader (Duel's End)": 13 }, lowTier: true, altOnly: true, note: 'Tier 0 only. Darth Vader must be Gear 13+; this is a one-character attempt.' }
  ],
  bh: [
    { name: 'Jaxxon', members: ['IG-90', 'Asajj Ventress (Dark Disciple)', '4-LOM', 'Zuckuss', 'Jaxxon'], best: true, note: 'Always the better pick.' },
    { name: 'B1', members: ['IG-90', 'Asajj Ventress (Dark Disciple)', '4-LOM', 'Zuckuss', 'Mercenary Guard Droid (B1)'], maxTier: 4, note: 'Fine up to Tier 4. After that B1 is dead weight next to Jaxxon.' },
    { name: 'IG lead · 4-LOM + Zuckuss', members: ['IG-90', '4-LOM', 'Zuckuss'], need: 0, relicRequirements: { '4-LOM': 1, 'Zuckuss': 1 }, tierMembers: ['4-LOM', 'Zuckuss'], maxTier: 1, fillerCount: 2, fillerNeed: 0, lowTier: true, note: 'Tier 0–1 specialist (up to 450,000 points). 4-LOM and Zuckuss must both be at Relic 1+; IG-90 leads, with any 2 spare 4★ units that are not committed to another team.' },
    { name: 'Solo 4-LOM', members: ['4-LOM'], maxTier: 0, gearRequirements: { '4-LOM': 13 }, lowTier: true, altOnly: true, note: 'Tier 0 only. 4-LOM must be Gear 13+; does not need filler characters.' },
    { name: 'Solo Zuckuss + friends', members: ['Zuckuss'], maxTier: 0, gearRequirements: { 'Zuckuss': 13 }, fillerCount: 4, fillerNeed: 0, lowTier: true, altOnly: true, note: 'Tier 0 only. Zuckuss must be Gear 13+ and needs four uncommitted 4★ filler units.' }
  ],
  isb: [
    { name: 'Concept + Maul', members: [PAR, DED, KX, STC, MAUL], best: true, note: 'Concept adds slightly more utility. Both Maul comps work perfectly; pick by which Stormtrooper you have.' },
    { name: 'Commander + Maul', members: [PAR, DED, KX, CMD, MAUL], note: 'Still better than going without Maul.' },
    { name: 'Concept + Commander', members: [PAR, DED, KX, STC, CMD], tag: 'No Maul' },
    { name: 'Partagaz · Dedra · KX + 2 random fillers', members: [PAR, DED, KX, { any: 'Any spare G12+ filler' }, { any: 'Any spare G12+ filler' }], need: 1, fillerNeed: 1, maxTier: 1, lowTier: true, note: 'Tier 0–1 only, up to 450,000 points. Partagaz, Dedra and KX plus any 2 uncommitted spare units at Gear 12+ make the only ISB specialist lineup that can reach Tier 1.' },
    { name: 'Partagaz · Dedra · KX', members: [PAR, DED, KX], need: 0, maxTier: 0, lowTier: true, note: 'Tier 0 only. These three can run the lower tier without any filler characters.' }
  ],
  glnr: [
    { name: 'Mando squad', members: ['The Mandalorian and Grogu', ZEB, GRO, 'Mara Jade Skywalker', 'Yoda & Chewie'], best: true, note: 'Works at every tier.' }
  ],
  carson: [
    { name: 'Adelphi', members: [CAR, ROT, GRO, R5, ADE], best: true, note: 'Best team, but takes units from the Mando squad. Best even if Mando is not activated.' },
    { name: 'Zeb', members: [CAR, ROT, GRO, R5, ZEB], note: 'Slightly worse, still works. Also takes units from the Mando squad.' },
    { name: 'Colonel Ward', members: [CAR, ROT, COL, R5, ADE], tag: 'RNG', note: 'Works but is an RNG fest. Not recommended if Mando is not available.' }
  ]
};
const ORD = ['1st', '2nd', '3rd', '4th', '5th', '6th'];
const altCount = id => (ALT_TEAMS[id] || []).length;
const altDisplayName = a => a.temporaryFallback
  ? `${a.name} (NOT RECOMMENDED)`
  : a.lowTier
    ? `${a.name} (${a.maxTier === 0 ? 'TIER 0 ONLY' : `TIER 0–${a.maxTier == null ? 1 : a.maxTier} ONLY`})`
    : a.name;
const soloDisplayName = s => s.name === 'Zuckuss' ? 'Zuckuss + friends' : s.name;
const soloTitle = s => `Solo ${soloDisplayName(s)} (TIER 0 ONLY)`;
const shownOf = (cap, eff) => (eff === 'low' && cap > 0) ? cap - 1 : cap;
function altEval(a, units, ctx) {
  ctx = ctx || {};
  const U = n => units[n] || { name: n, owned: false };
  const slots = (a.members ? a.members.filter(m => typeof m !== 'string').length : 0) + (a.fillerCount || 0);
  let members;
  if (a.dynamic) {
    members = [a.leader, ...NR_POOL.filter(n => units[n] && units[n].owned && !(ctx.usedElsewhere && ctx.usedElsewhere.has(keyOf(units, n)))).sort((x, y) => memberTier(units[y]) - memberTier(units[x])).slice(0, 4)];
  } else {
    let fill = null;
    if (slots) {
      const named = new Set((a.members || []).filter(m => typeof m === 'string').map(n => keyOf(units, n)));
      const needFill = a.fillerNeed == null ? 1 : a.fillerNeed;
      const candidates = RAID_NAMES.filter(n => units[n] && units[n].owned && !named.has(keyOf(units, n)) &&
        !(ctx.usedElsewhere && ctx.usedElsewhere.has(keyOf(units, n))) &&
        !(ctx.soloKeys && ctx.soloKeys.has(keyOf(units, n))) && memberTier(units[n]) >= needFill)
        .sort((x, y) => memberTier(units[x]) - memberTier(units[y]));
      fill = (ctx.threeFill && ctx.threeFill.length === slots) ? ctx.threeFill : candidates.slice(0, slots);
    }
    let k = 0;
    members = (a.members || []).map(m => {
      if (typeof m === 'string') return m;
      const f = fill && fill[k]; k++;
      return f || m;
    });
    for (let i = 0; i < (a.fillerCount || 0); i++) {
      const f = fill && fill[k]; k++;
      members.push(f || { any: 'Any spare' });
    }
  }
  const real = members.filter(m => typeof m === 'string');
  const need = Math.max(0, a.need || 0);
  const miss = real.filter(n => {
    const u = U(n);
    const tierNeed = a.requirements && a.requirements[n] != null ? a.requirements[n] : need;
    const gearNeed = a.gearRequirements && a.gearRequirements[n];
    const relicNeed = a.relicRequirements && a.relicRequirements[n];
    return memberTier(u) < tierNeed || (gearNeed != null && (!u.owned || u.gear < gearNeed)) || (relicNeed != null && (!u.owned || u.relic < relicNeed));
  });
  const incomplete = members.some(m => typeof m !== 'string') || (a.dynamic && members.length < 5);
  const tierNames = a.tierMembers || real;
  const tier = (incomplete || miss.length) ? -1 : Math.min(...tierNames.map(n => memberTier(U(n))));
  const cap = tier < 0 ? -1 : a.maxTier == null ? tier : Math.min(tier, a.maxTier);
  return { members, real, tier, cap, miss, incomplete, U, low: tier >= 0 && a.minTier != null && tier < a.minTier };
}
const altAvail = (a, e) => e.tier >= 0 && !e.low;
function attemptMembers(x) {
  if (x.kind === 'solo') return [x.x.s.name, ...(x.x.fill || [])];
  return x.r.three ? [...x.r.three.core, ...x.r.three.fill] : x.r.ev.best.members;
}
function altContext(id, units, eff, plan) {
  const ent = plan.find(x => x.kind === 'team' && x.r.t.id === id), r = ent && ent.r;
  const solos = plan.filter(x => x.kind === 'solo' && x.x.t.id === id).map(x => x.x);
  const usedElsewhere = new Set();
  plan.forEach(x => {
    if (x === ent || (x.kind === 'solo' && x.x.s.team === id)) return;
    attemptMembers(x).forEach(n => usedElsewhere.add(keyOf(units, n)));
  });
  const list = [...(ALT_TEAMS[id] || [])];
  if (r && r.temporaryFallback) {
    list.push({
      name: 'Temporary fallback',
      members: [...r.ev.best.members],
      temporaryFallback: true,
      note: 'This is an automatically assembled stopgap, not a tested or recommended squad. Use it only because none of the listed full recommended teams is currently ready; work toward one of the established teams in this Alternative Teams panel.'
    });
  }
  const soloKeys = new Set(SOLOS.map(s => keyOf(units, s.name)));
  const evs = list.map(a => {
    const threeFill = r && r.compName === a.name && r.three ? r.three.fill : null;
    const e = altEval(a, units, { usedElsewhere, threeFill, soloKeys });
    e.blocked = e.real.some(n => usedElsewhere.has(keyOf(units, n)));
    return e;
  });
  const pts = evs.map((e, i) => altAvail(list[i], e) && !e.blocked ? ptsOf(shownOf(e.cap, eff)) : 0);
  let auto;
  if (!r && solos.length) auto = 'solo';
  else if (r && r.compName) {
    const selected = list.findIndex((a, i) => a.name === r.compName && pts[i] > 0);
    auto = selected >= 0 ? selected : 'base';
  } else if (r) auto = 'base';
  else auto = solos.length ? 'solo' : 0;
  const basePts = r ? ptsOf(r.shown) : solos.length * ptsOf(0);
  const mx = Math.max(basePts, ...pts, 0);
  let bestIdx = -1;
  if (r && r.compName) {
    const current = list.findIndex(a => a.name === r.compName);
    if (current >= 0 && pts[current] === mx && mx > 0) bestIdx = current;
  }
  if (bestIdx < 0 && mx > basePts) bestIdx = pts.findIndex(p => p === mx);
  const hasBest = mx > 0;
  return { r, solos, evs, pts, auto, list, mx, basePts, bestIdx, hasBest, usedElsewhere };
}
function pickedSel(id, ctx) {
  const s = raid.sel[id];
  if (s === 'base') return 'base';
  if (typeof s === 'string' && s.startsWith('solo:')) return s;
  if (s === 'solo') return ctx.solos.length ? 'solo' : ctx.auto;
  /* Keep manual picks even when not ready or blocked so the user can inspect the red/0-point state. */
  if (typeof s === 'number' && Number.isInteger(s) && s >= 0 && s < ctx.evs.length) return s;
  return ctx.auto;
}
const altBtnHTML = id => altCount(id) ? `<button type="button" class="altbtn${raid.alt && raid.alt.id === id ? ' on' : ''}" data-alt="${esc(id)}" title="Show alternative teams"><span>Alternative teams</span><b>${altCount(id)}</b></button>` : '';
const strategyBtnHTML = (id, soloName = '') => `<button type="button" class="strategy-launch" data-strategy="${esc(id)}"${soloName ? ` data-strategy-solo="${esc(soloName)}"` : ''} title="Open strategy for this team">Strategy</button>`;
const teamActionsHTML = (id, soloName = '') => `${altBtnHTML(id)}${strategyBtnHTML(id, soloName)}`;

function miniCard(m, units, def) {
  if (typeof m !== 'string') return `<div class="mc-w" title="${esc(m.any)}"><div class="mc"><div class="qm">?</div></div><div class="mn2">${esc(m.any)}</div><div class="ms2">G12+</div></div>`;
  const u = units[m] || { name: m, owned: false };
  return `<div class="mc-w${u.owned ? '' : ' locked'}" title="${esc(m)}: ${stateText(u)}"><div class="mc"><div style="position:relative">${cardHTML({ ...u, name: m }, def, u.icons || [])}</div></div><div class="mn2">${esc(m)}</div></div>`;
}
function altRowHTML(def, a, e, i, on, eff, units, ctx) {
  const av = altAvail(a, e) && !e.blocked, best = ctx.bestIdx === i;
  const pts = av ? ptsOf(shownOf(e.cap, eff)) : 0;
  const suboptimal = on && pts < ctx.mx, recommended = best && !on && !a.temporaryFallback;
  const chip = e.blocked ? ['bad', 'Unavailable · used elsewhere'] : !av ? ['bad', 'Unavailable · 0 pts'] : [pts < ctx.mx ? 'bad' : '', `Tier ${shownOf(e.cap, eff)} · ${fmtNum(pts)}`];
  const label = altDisplayName(a);
  const position = a.temporaryFallback ? 'FALLBACK' : `${ORD[i] || (i + 1) + 'th'}${best ? ' · BEST' : ''}`;
  return `<div class="ar${av ? ' avail' : ''}${best && !a.temporaryFallback ? ' best' : ''}${a.temporaryFallback ? ' temporary-fallback' : ''}${on ? ' on' : ''}${suboptimal ? ' suboptimal' : ''}${recommended ? ' recommended' : ''}" data-pick="${i}" role="button" tabindex="0" aria-label="${esc(label)}${av ? '' : ', unavailable, zero points'}" title="${esc(label)}">
    <div class="ar-h"><span class="ar-l">${position}</span><span class="ar-n">${esc(label)}</span>${a.temporaryFallback ? '<span class="ar-tag">TEMPORARY</span>' : (a.tag ? `<span class="ar-tag">${esc(a.tag)}</span>` : '')}<span class="ar-t ${chip[0]}">${chip[1]}</span></div>
    <div class="ar-crew">${e.members.map(m => miniCard(m, units, def)).join('')}</div></div>`;
}
function soloRowHTML(x, on, def, units, best) {
  const label = soloTitle(x.s);
  return `<div class="ar${best ? ' best' : ''} avail${on ? ' on' : ''}" data-pick="solo" role="button" tabindex="0" title="${esc(label)}">
    <div class="ar-h"><span class="ar-l">${best ? '1st · BEST' : 'SOLO'}</span><span class="ar-n">${esc(label)}</span><span class="ar-t">Tier 0 · ${fmtNum(ptsOf(0))}</span></div>
    <div class="ar-crew">${[x.s.name, ...x.fill].map(n => miniCard(n, units, def)).join('')}</div></div>`;
}
function altPanelHTML(id, units, eff, plan) {
  const def = RAID_TEAMS.find(d => d.id === id), ctx = altContext(id, units, eff, plan), sel = pickedSel(id, ctx);
  let rowIndex = 0;
  const wrapRow = html => `<div class="ar-entry" style="--row-index:${rowIndex++}">${html}</div>`;
  const mainRows = ctx.list.map((a, i) => ({ a, i })).filter(x => !x.a.lowTier)
    .map(x => wrapRow(altRowHTML(def, x.a, ctx.evs[x.i], x.i, sel === x.i, eff, units, ctx))).join('');
  const low = ctx.list.map((a, i) => ({ a, i })).filter(x => x.a.lowTier);
  const lowRows = low.map(x => wrapRow(altRowHTML(def, x.a, ctx.evs[x.i], x.i, sel === x.i, eff, units, ctx))).join('');
  const lowSelected = typeof sel === 'number' && !!ctx.list[sel] && !!ctx.list[sel].lowTier;
  const specialist = low.length ? `<details class="ar-group"${lowSelected ? ' open' : ''}><summary><span>Tier 0–1 specialist teams</span><span>${low.length} options</span></summary>${lowRows}</details>` : '';
  const soloBest = ctx.auto === 'solo' && ctx.basePts >= ctx.mx;
  const soloRows = ctx.solos.map(x => wrapRow(soloRowHTML(x, sel === 'solo', def, units, soloBest))).join('');
  const rows = soloBest ? `${soloRows}${mainRows}${specialist}` : `${mainRows}${specialist}${soloRows}`;
  const fallbackGuide = ctx.r && ctx.r.temporaryFallback ? `<div class="ap-fallback-guide"><b>ONLY AVAILABLE FULL TEAM — NOT RECOMMENDED</b><br>This roster has no ready curated full team for this squad. The temporary lineup is assembled from the remaining eligible characters, but it is not a tested recommendation and may perform poorly. Build toward one of the established full teams listed above.</div>` : '';
  return `<div class="ap-top">${esc(def.name)} <span>· choose between the teams</span><button type="button" class="ap-x" data-alt-x aria-label="Close">×</button></div>
    <div class="ap-guide"><b>The first team listed is the easiest squad to score with.</b> Teams in Tier 0–1 specialists only work for Tier 0 and Tier 1; they cannot score above Tier 1.</div>${fallbackGuide}${rows}`;
}
function renderAlt() {
  const p = refs.altPanel, v = raid.view, mountEl = document.getElementById('mount');
  refs.raidBox.querySelectorAll('.altbtn[data-alt]').forEach(button => {
    button.classList.toggle('on', !!raid.alt && button.dataset.alt === raid.alt.id);
  });
  const entry = v && raid.alt && v.plan.find(x =>
    (x.kind === 'team' && x.r.t.id === raid.alt.id) ||
    (x.kind === 'solo' && x.x.s.team === raid.alt.id));
  const show = !!(raid.open && raid.data && !raid.loading && entry && ALT_TEAMS[raid.alt.id]);
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  if (!show) {
    if (p._altCloseTimer) { clearTimeout(p._altCloseTimer); p._altCloseTimer = null; }
    if (p._altOpenTimer) { clearTimeout(p._altOpenTimer); p._altOpenTimer = null; }
    if (!p.hidden && p.dataset.visible === 'true') {
      p.dataset.visible = 'closing';
      p.classList.remove('is-opening');
      p.classList.add('is-closing');
      p.setAttribute('aria-hidden', 'true');
      const finishClose = () => {
        p.hidden = true;
        p.classList.remove('is-closing', 'is-opening');
        p.dataset.visible = 'false';
        p.dataset.altId = '';
        p.innerHTML = '';
        mountEl.classList.remove('alt-open');
        p._altCloseTimer = null;
      };
      p._altCloseTimer = window.setTimeout(finishClose, reducedMotion ? 0 : 220);
    } else {
      p.hidden = true;
      p.classList.remove('is-closing', 'is-opening');
      p.dataset.visible = 'false';
      mountEl.classList.remove('alt-open');
    }
    if (!(raid.open && raid.data)) raid.alt = null;
    return;
  }

  if (p._altCloseTimer) { clearTimeout(p._altCloseTimer); p._altCloseTimer = null; }
  const nextId = raid.alt.id;
  const entering = p.dataset.visible !== 'true' || p.dataset.altId !== nextId;
  const st = p.scrollTop;
  p.hidden = false;
  p.classList.remove('is-closing', 'is-opening');
  p.dataset.visible = 'true';
  p.dataset.altId = nextId;
  p.setAttribute('aria-hidden', 'false');
  mountEl.classList.add('alt-open');
  p.innerHTML = altPanelHTML(nextId, v.units, v.eff, v.plan);
  p.scrollTop = st;

  if (entering && !reducedMotion) {
    /* Force a fresh animation when switching from a closed panel or another squad. */
    void p.offsetWidth;
    p.classList.add('is-opening');
    if (p._altOpenTimer) clearTimeout(p._altOpenTimer);
    const count = p.querySelectorAll('.ar-entry').length;
    const total = 320 + Math.max(0, count - 1) * 18;
    p._altOpenTimer = window.setTimeout(() => {
      p.classList.remove('is-opening');
      p._altOpenTimer = null;
    }, total);
  } else {
    p.classList.remove('is-opening');
    if (p._altOpenTimer) { clearTimeout(p._altOpenTimer); p._altOpenTimer = null; }
  }
  p.style.setProperty('--alt-row-count', p.querySelectorAll('.ar-entry').length || 1);
}
function openAlt(id) {
  raid.alt = (raid.alt && raid.alt.id === id) ? null : { id };
  renderAlt();
}
function pickAlt(v) {
  if (!raid.alt) return;
  raid.sel[raid.alt.id] = v === 'solo' ? 'solo' : +v;
  raid.key = ''; renderRaid();
}

/* ---- Strategy overlay and six-faction composition selector ------------------------------- */
function openStrategy(id, soloName) {
  if (strategy.altCloseTimer) { clearTimeout(strategy.altCloseTimer); strategy.altCloseTimer = null; }
  if (strategy.animTimer) { clearTimeout(strategy.animTimer); strategy.animTimer = null; }
  strategy.open = true;
  strategy.altOpen = false;
  strategy.altClosing = false;
  strategy.altEntering = false;
  strategy.closeWithPicker = false;
  strategy.teamId = id;
  strategy.soloName = soloName || null;
  if (soloName) raid.sel[id] = `solo:${soloName}`;
  strategy.expandedFactions = new Set([id]);
  renderStrategy();
}
function closeStrategy() {
  if (strategy.altCloseTimer) { clearTimeout(strategy.altCloseTimer); strategy.altCloseTimer = null; }
  if (strategy.animTimer) { clearTimeout(strategy.animTimer); strategy.animTimer = null; }
  /* Keep the selector-open layout in place during the full close animation.
     Both panels sink from their current positions; the Strategy dialog must not recenter first. */
  strategy.closeWithPicker = strategy.altOpen;
  strategy.open = false;
  strategy.altOpen = false;
  strategy.altClosing = false;
  strategy.altEntering = false;
  renderStrategy();
}
function strategyTeamPreviewHTML(id, units, eff, plan) {
  const entry = plan.find(x => (x.kind === 'team' && x.r.t.id === id) || (x.kind === 'solo' && x.x.s.team === id));
  if (!entry) return '<div class="strategy-empty">No attempt is currently assigned to this team.</div>';
  const html = entry.kind === 'solo' ? soloHTML(entry.x, units) : teamView(entry.r, units, eff, plan);
  const scratch = document.createElement('div');
  scratch.innerHTML = html;
  const team = scratch.querySelector('.team');
  if (!team) return '<div class="strategy-empty">No team composition is available.</div>';
  /* The selected-team box deliberately contains only tier information and the crew.
     Team names and the normal explanatory/next-score-gate copy do not belong here. */
  team.querySelectorAll('.tname, .advice, .team-actions').forEach(el => el.remove());
  team.classList.add('strategy-compact-team');
  team.querySelectorAll('.m').forEach((el, i) => el.style.setProperty('--row-index', i));
  return team.outerHTML;
}
function strategySoloOptionHTML(x, selected, def, units, best) {
  const label = soloTitle(x.s);
  const base = soloRowHTML(x, selected, def, units, best);
  return base.replace('data-pick="solo"', `data-strategy-pick="solo:${esc(x.s.name)}" data-strategy-team="${esc(def.id)}"`);
}
function strategyBaseOptionHTML(def, ctx, units, selected) {
  const r = ctx.r;
  const members = r ? attemptMembers({ kind: 'team', r }) : [];
  const pts = r && !r.t.skipped ? ptsOf(r.shown) : 0;
  const label = r && r.compName
    ? ((ALT_TEAMS[def.id] || []).find(a => a.name === r.compName) ? altDisplayName((ALT_TEAMS[def.id] || []).find(a => a.name === r.compName)) : r.compName)
    : 'Planner recommended lineup';
  return `<div class="ar strategy-base-option${selected ? ' on' : ''}${r && !r.t.skipped ? ' avail' : ''}" data-strategy-pick="base" data-strategy-team="${esc(def.id)}" role="button" tabindex="0" title="Return to the planner's recommended lineup">
    <div class="ar-h"><span class="ar-l">DEFAULT</span><span class="ar-n">${esc(label)}</span><span class="ar-t">${pts ? fmtNum(pts) : 'No full team'}</span></div>
    ${members.length ? `<div class="ar-crew">${members.map(n => miniCard(n, units, def)).join('')}</div>` : '<div class="strategy-empty">No full team is currently assigned.</div>'}
  </div>`;
}
function strategyFactionHTML(def, units, eff, plan) {
  const ctx = altContext(def.id, units, eff, plan);
  const sel = pickedSel(def.id, ctx);
  const expanded = strategy.expandedFactions.has(def.id);
  let rowIndex = 0;
  const wrap = html => `<div class="ar-entry" style="--row-index:${rowIndex++}">${html}</div>`;
  const baseMembers = ctx.r ? attemptMembers({ kind: 'team', r: ctx.r }) : [];
  const baseSignature = [...baseMembers].sort().join('|');
  const baseAlreadyListed = !!baseMembers.length && ctx.evs.some(e => [...e.real].sort().join('|') === baseSignature);
  const base = (!baseAlreadyListed || sel === 'base') ? wrap(strategyBaseOptionHTML(def, ctx, units, sel === 'base')) : '';
  const mainRows = ctx.list.map((a, i) => ({ a, i })).filter(x => !x.a.lowTier)
    .map(x => {
      let html = altRowHTML(def, x.a, ctx.evs[x.i], x.i, sel === x.i, eff, units, ctx);
      html = html.replace(`data-pick="${x.i}"`, `data-strategy-pick="${x.i}" data-strategy-team="${esc(def.id)}"`);
      return wrap(html);
    }).join('');
  const low = ctx.list.map((a, i) => ({ a, i })).filter(x => x.a.lowTier);
  const lowRows = low.map(x => {
    let html = altRowHTML(def, x.a, ctx.evs[x.i], x.i, sel === x.i, eff, units, ctx);
    html = html.replace(`data-pick="${x.i}"`, `data-strategy-pick="${x.i}" data-strategy-team="${esc(def.id)}"`);
    return wrap(html);
  }).join('');
  const lowSelected = typeof sel === 'number' && !!ctx.list[sel] && !!ctx.list[sel].lowTier;
  const specialists = low.length ? `<details class="ar-group"${lowSelected ? ' open' : ''}><summary><span>Tier 0–1 specialist teams</span><span>${low.length} options</span></summary>${lowRows}</details>` : '';
  const soloRows = ctx.solos.map(x => wrap(strategySoloOptionHTML(x, sel === `solo:${x.s.name}` || sel === 'solo', def, units, ctx.auto === 'solo' && ctx.basePts >= ctx.mx))).join('');
  const fallbackGuide = ctx.r && ctx.r.temporaryFallback ? `<div class="ap-fallback-guide"><b>ONLY AVAILABLE FULL TEAM — NOT RECOMMENDED</b><br>Temporary stopgap only. Work toward one of the recommended teams.</div>` : '';
  const content = `${base}${mainRows}${specialists}${soloRows}${fallbackGuide}`;
  return `<details class="strategy-faction" data-strategy-faction="${esc(def.id)}"${expanded ? ' open' : ''}>
    <summary><span>${esc(def.name)}</span></summary>
    <div class="strategy-faction-options">${content || '<div class="strategy-empty">No alternatives configured.</div>'}</div>
  </details>`;
}

const STRATEGY_TARGET_POSITIONS = {
  arm1: { label: 'Arm 1', x: 29.60, y: 46.23 },
  arm3: { label: 'Arm 3', x: 54.47, y: 48.67 },
  arm2: { label: 'Arm 2', x: 47.14, y: 45.23 },
  arm4: { label: 'Arm 4', x: 78.61, y: 48.12 },
  head2: { label: 'Head 2', x: 65.09, y: 19.50 },
  head1: { label: 'Head 1', x: 38.53, y: 12.96 }
};
const DEFAULT_DROID_KILL_ORDER = ['arm1', 'arm3', 'arm2', 'arm4', 'head2', 'head1'];
const CARSON_KILL_ORDER = ['arm1', 'head1', 'arm3', 'arm4', 'head2', 'arm2'];
const strategyKey = value => String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, '');

function strategySelectedTeamInfo(units, eff, plan) {
  const id = strategy.teamId;
  if (!id) return { members: [], tier: -1, compName: '', compIndex: -1, entry: null };

  const manual = raid.sel[id];
  const hasManualSelection = typeof manual === 'number' || manual === 'base' ||
    (typeof manual === 'string' && manual.startsWith('solo:'));
  if (hasManualSelection) {
    const ctx = altContext(id, units, eff, plan);
    const selected = pickedSel(id, ctx);
    if (typeof selected === 'number' && ctx.evs[selected]) {
      const evaluation = ctx.evs[selected];
      return {
        members: [...new Set(evaluation.members.filter(n => typeof n === 'string'))],
        tier: shownOf(evaluation.cap, eff),
        compName: ctx.list[selected] && ctx.list[selected].name || '',
        compIndex: selected,
        entry: null
      };
    }
    if (selected === 'base' && ctx.r) {
      const pseudo = { kind: 'team', r: ctx.r };
      return {
        members: [...new Set(attemptMembers(pseudo).filter(n => typeof n === 'string'))],
        tier: ctx.r.shown,
        compName: ctx.r.compName || '',
        compIndex: -1,
        entry: null
      };
    }
    if (typeof selected === 'string' && selected.startsWith('solo:')) {
      const name = decodeURIComponent(selected.slice(5));
      return { members: [name], tier: 0, compName: selected, compIndex: -1, entry: null };
    }
  }
  if (strategy.soloName) return { members: [strategy.soloName], tier: 0, compName: `solo:${strategy.soloName}`, compIndex: -1, entry: null };

  // Keep the existing fast path for the planner's active recommendation. Most opens
  // need no alternative evaluation; only a deliberate picker selection overrides it.
  const entry = plan.find(x => (x.kind === 'team' && x.r.t.id === id) || (x.kind === 'solo' && x.x.s.team === id));
  if (entry) {
    const members = [...new Set(attemptMembers(entry).filter(n => typeof n === 'string'))];
    const compName = entry.kind === 'team' ? (entry.r.compName || '') : `solo:${entry.x.s.name}`;
    const compIndex = entry.kind === 'team' ? (ALT_TEAMS[id] || []).findIndex(a => a.name === compName) : -1;
    return { members, tier: entry.kind === 'team' ? entry.r.shown : 0, compName, compIndex, entry };
  }

  const ctx = altContext(id, units, eff, plan);
  const selected = pickedSel(id, ctx);
  if (typeof selected === 'number' && ctx.evs[selected]) {
    const evaluation = ctx.evs[selected];
    return {
      members: [...new Set(evaluation.members.filter(n => typeof n === 'string'))],
      tier: shownOf(evaluation.cap, eff),
      compName: ctx.list[selected] && ctx.list[selected].name || '',
      compIndex: selected,
      entry: null
    };
  }
  return { members: [], tier: -1, compName: '', compIndex: -1, entry: null };
}
function strategyCarsonVariant(units, eff, plan) {
  if (strategy.teamId !== 'carson' || strategy.soloName) return -1;
  const info = strategySelectedTeamInfo(units, eff, plan);
  if (info.compIndex >= 0) return info.compIndex;
  if (info.compName) {
    const byName = ALT_TEAMS.carson.findIndex(a => a.name === info.compName);
    if (byName >= 0) return byName;
  }
  const ctx = altContext('carson', units, eff, plan);
  const selected = pickedSel('carson', ctx);
  return typeof selected === 'number' ? selected : -1;
}

function ensureStrategyAssets() {
  if (!strategyAssets.data && !strategyAssets.promise && !strategyAssets.failed) {
    const loadStrategyAssets = () => fetch('/api/strategy/assets').then(response => {
      if (response.status === 202) {
        return new Promise(resolve => setTimeout(resolve, 1800)).then(loadStrategyAssets);
      }
      if (!response.ok) throw new Error(`Strategy asset API returned ${response.status}`);
      return response.json();
    });
    strategyAssets.promise = loadStrategyAssets()
      .then(data => { strategyAssets.data = data || { units: {}, effects: [], abilityCatalog: [] }; })
      .catch(error => {
        strategyAssets.failed = true;
        strategyAssets.data = { units: {}, effects: [], abilityCatalog: [], warnings: [String(error)] };
      })
      .finally(() => {
        strategyAssets.promise = null;
        if (strategy.open && raid.view) renderStrategy();
      });
  }
  if (!strategyModifiers.data && !strategyModifiers.promise && !strategyModifiers.failed) {
    strategyModifiers.promise = fetch('/raid/strategy/important_modifiers.json')
      .then(response => {
        if (!response.ok) throw new Error(`Important Modifiers file returned ${response.status}`);
        return response.json();
      })
      .then(data => { strategyModifiers.data = data || { tiers: [] }; })
      .catch(error => {
        strategyModifiers.failed = true;
        strategyModifiers.data = { tiers: [], warnings: [String(error)] };
      })
      .finally(() => {
        strategyModifiers.promise = null;
        if (strategy.open && raid.view) renderStrategy();
      });
  }
}

function strategyFindAbility(assets, unitName, wantedName, iconHint) {
  const unitAbilities = assets && assets.units && assets.units[unitName] ? assets.units[unitName].abilities || [] : [];
  const catalogue = assets && Array.isArray(assets.abilityCatalog) ? assets.abilityCatalog : [];
  const abilities = unitAbilities.length ? unitAbilities : catalogue;
  const wanted = strategyKey(wantedName);
  const hint = strategyKey(iconHint);
  return abilities.find(a => strategyKey(a.name) === wanted)
    || abilities.find(a => strategyKey(a.name).includes(wanted) || strategyKey(a.id).includes(wanted))
    || (hint ? abilities.find(a => strategyKey(a.icon).includes(hint) || strategyKey(a.id).includes(hint)) : null)
    || catalogue.find(a => strategyKey(a.name) === wanted || strategyKey(a.id) === wanted)
    || (hint ? catalogue.find(a => strategyKey(a.icon).includes(hint) || strategyKey(a.id).includes(hint)) : null);
}

function strategyFindEffect(assets, wantedName) {
  const effects = assets && Array.isArray(assets.effects) ? assets.effects : [];
  const wanted = strategyKey(wantedName);
  return effects.find(effect => strategyKey(effect.name) === wanted)
    || effects.find(effect => strategyKey(effect.id).includes(wanted) || strategyKey(effect.icon).includes(wanted));
}

function strategyIconFrame(item, label, fallback) {
  const urls = item && Array.isArray(item.iconUrls) ? item.iconUrls.filter(Boolean) : [];
  if (!urls.length) return `<span class="sg-icon-frame is-missing"><span class="sg-icon-fallback" aria-hidden="true">${esc(fallback)}</span></span>`;
  return `<span class="sg-icon-frame"><img data-game-icon data-icon-urls="${esc(JSON.stringify(urls))}" src="${esc(urls[0])}" alt="" title="${esc(label)}"><span class="sg-icon-fallback" aria-hidden="true">${esc(fallback)}</span></span>`;
}

function strategyAbilityBadge(assets, unitName, abilityName, slot, fallback, iconHint) {
  const ability = strategyFindAbility(assets, unitName, abilityName, iconHint);
  return `<span class="sg-ability">${strategyIconFrame(ability, `${unitName}: ${abilityName}`, fallback)}<span>${esc(slot)} · ${esc(abilityName)}</span></span>`;
}

const STRATEGY_EFFECT_TYPE_OVERRIDES = Object.freeze({
  ontherun: 'debuff', bleed: 'debuff', expose: 'debuff', undermine: 'debuff', vulnerable: 'debuff',
  daze: 'debuff', overheat: 'debuff', buffimmunity: 'debuff',
  keenstratagem: 'buff', taunt: 'buff', retribution: 'buff', protectionup: 'buff',
  defenseup: 'buff', healthup: 'buff', offenseup: 'buff', speedup: 'buff',
  deflectiveward: 'buff', defensepenetration: 'buff', criticalhitimmunity: 'buff'
});
function strategyEffectKind(effect, effectName, explicitKind) {
  const raw = String((effect && (effect.statusType || effect.effectType || effect.type)) || '').toLowerCase();
  if (/debuff|negative|harmful/.test(raw)) return 'debuff';
  if (/buff|positive|beneficial/.test(raw)) return 'buff';
  if (explicitKind === 'buff' || explicitKind === 'debuff') return explicitKind;
  return STRATEGY_EFFECT_TYPE_OVERRIDES[strategyKey(effectName)] || 'neutral';
}
function strategyEffectBadge(assets, effectName, fallback, explicitKind) {
  const effect = strategyFindEffect(assets, effectName);
  const kind = strategyEffectKind(effect, effectName, explicitKind);
  const kindClass = kind === 'buff' || kind === 'debuff' ? ` is-${kind}` : '';
  return `<span class="sg-effect${kindClass}">${strategyIconFrame(effect, effectName, fallback)}<span>${esc(effectName)}</span></span>`;
}
function strategyInlineIcon(item, label, fallback, kind, displayName = label) {
  const urls = item && Array.isArray(item.iconUrls) ? item.iconUrls.filter(Boolean) : [];
  const kindClass = kind === 'buff' || kind === 'debuff' ? ` is-${kind}` : '';
  const icon = urls.length
    ? `<span class="sg-inline-icon${kindClass}" title="${esc(label)}"><img data-game-icon data-icon-urls="${esc(JSON.stringify(urls))}" src="${esc(urls[0])}" alt=""><span class="sg-inline-fallback" aria-hidden="true">${esc(fallback)}</span></span>`
    : `<span class="sg-inline-icon is-missing${kindClass}" title="${esc(label)}"><span class="sg-inline-fallback">${esc(fallback)}</span></span>`;
  return `<span class="sg-inline-term">${icon}<span class="sg-inline-term-name">${esc(displayName || label)}</span></span>`;
}
function strategyInlineEffect(assets, effectName, explicitKind, displayName) {
  const effect = strategyFindEffect(assets, effectName);
  const kind = strategyEffectKind(effect, effectName, explicitKind);
  return strategyInlineIcon(effect, effectName, 'FX', kind, displayName || effectName);
}
function strategyInlineAbility(assets, unitName, abilityName, displayName) {
  const ability = strategyFindAbility(assets, unitName, abilityName);
  return strategyInlineIcon(ability, `${unitName}: ${abilityName}`, 'AB', 'ability', displayName || abilityName);
}
function strategyInlineAbilityType(assets, unitName, type) {
  const unitAbilities = assets && assets.units && assets.units[unitName] ? assets.units[unitName].abilities || [] : [];
  const wanted = strategyKey(type);
  const found = unitAbilities.filter(a => {
    const types = [a.skillType, ...(Array.isArray(a.skillTypes) ? a.skillTypes : [])].filter(Boolean).map(strategyKey);
    return types.some(value => value.includes(wanted)) && a.iconUrls && a.iconUrls.length;
  });
  if (!found.length) return strategyInlineIcon(null, `${unitName}: ${type}`, type === 'special' ? 'SP' : 'AB', 'ability', type === 'special' ? 'Special' : 'Basic');
  return found.map(ability => strategyInlineIcon(ability, `${unitName}: ${ability.name || type}`, type === 'special' ? 'SP' : 'AB', 'ability', ability.name || (type === 'special' ? 'Special' : 'Basic'))).join(' ');
}

const CARSON_TARGET_KILL_ICONS = Object.freeze({ arm1: 1, head1: 2, arm3: 3, arm4: 4, head2: 5, arm2: 6, core: 2 });
function strategyTargetBadge(target, targetKind) {
  const lockOnNumber = CARSON_TARGET_KILL_ICONS[targetKind];
  const icon = lockOnNumber
    ? `<img class="sg-target-icon" src="/raid/targets/lockon_hit_${lockOnNumber}.png" alt="" aria-hidden="true">`
    : '';
  return `<span class="sg-target">${icon}<span>${esc(target)}</span></span>`;
}

function strategyTargetMarkersHTML(order) {
  return order.map((target, index) => {
    const info = STRATEGY_TARGET_POSITIONS[target];
    if (!info) return '';
    return `<img class="strategy-hit" src="/raid/targets/lockon_hit_${index + 1}.png" alt="" aria-hidden="true" data-target="${esc(target)}" style="--target-x:${info.x}%;--target-y:${info.y}%">`;
  }).join('');
}

function strategyGuidePanelsHTML(assets, variant) {
  const rotta = strategyAbilityBadge(assets, 'Rotta the Hutt', "Knock 'Em Dead", 'Special 1', 'SP1', 'raccoon_special01');
  const bleed = strategyEffectBadge(assets, 'Bleed', 'DEB', 'debuff');
  const onTheRun = strategyEffectBadge(assets, 'On the Run', 'DEB', 'debuff');
  const expose = strategyEffectBadge(assets, 'Expose', 'DEB', 'debuff');
  const leftArm = strategyTargetBadge('Left Detonator Arm', 'arm1');
  const core = strategyTargetBadge('Core', 'core');
  const setup = variant === 2
    ? `<section class="sg-panel sg-wide sg-setup-panel"><h3 class="sg-heading">Setup</h3><p class="sg-copy">Rotta needs very high Offense to take down the arms. This team is heavily RNG-dependent.</p></section>`
    : `<section class="sg-panel sg-wide sg-setup-panel"><h3 class="sg-heading">Setup</h3><p class="sg-copy">Mod <strong>Grogu</strong> for maximum Speed. He must take the first turn.</p></section>`;
  let opening = '';
  if (variant === 2) {
    opening = `<section class="sg-panel sg-wide sg-opening-panel"><h3 class="sg-heading">Opening</h3><div class="sg-steps"><div class="sg-step"><div class="sg-step-copy"><strong>Rotta:</strong> Use ${rotta} on ${leftArm}. It applies ${bleed} and calls a mass assist. Rotta attacks again; the Bleed grants him <span class="sg-bonus">+50% Offense</span> and <span class="sg-bonus">+30% Turn Meter</span>.</div></div></div></section>`;
  } else {
    const grogu = strategyAbilityBadge(assets, 'Grogu & Anzellans', 'Strapped In', 'Special 2', 'SP2', 'gopherants_special02');
    opening = `<section class="sg-panel sg-wide sg-opening-panel"><h3 class="sg-heading">Opening</h3><div class="sg-steps">
      <div class="sg-step"><div class="sg-step-copy"><strong>Grogu:</strong> Use ${grogu} on ${core}. This applies ${onTheRun}.</div></div>
      <div class="sg-step"><div class="sg-step-copy"><strong>Rotta:</strong> Use ${rotta} on ${leftArm}. It applies ${bleed} and calls a mass assist. Rotta attacks again; the Bleed grants him <span class="sg-bonus">+50% Offense</span> and <span class="sg-bonus">+30% Turn Meter</span>.</div></div>
    </div></section>`;
  }
  const turns = [`<li class="sg-step"><div class="sg-step-copy"><strong>Rotta:</strong> If a Detonator Arm has ${bleed}, always target a bleeding arm for <span class="sg-bonus">+50% Offense</span> and <span class="sg-bonus">+30% Turn Meter</span>. Prefer ${leftArm}.</div></li>`];
  if (variant === 0 || variant === 1) {
    turns.push(`<li class="sg-step"><div class="sg-step-copy"><strong>Grogu &amp; R5-D4:</strong> If the ${core} has ${onTheRun}, keep targeting it. This applies 6 ${expose}, rapidly consuming <strong class="sg-effect-text">Detonation stacks</strong>.</div></li>`);
  }
  if (variant === 0) {
    const adelphi = strategyAbilityBadge(assets, 'Adelphi Ranger', "Sentinel's Strike", 'Special 1', 'SP1', 'adelphiranger_special01');
    turns.push(`<li class="sg-step"><div class="sg-step-copy"><strong>Adelphi Ranger:</strong> Use ${adelphi} first to call the mass assist. Target ${leftArm} or ${core}, depending on the situation.</div></li>`);
  }
  if (variant === 2) {
    turns.push(`<li class="sg-step"><div class="sg-step-copy"><strong>Colonel Ward &amp; R5-D4:</strong> Once the Left Detonator Arm falls and the ${core} gains ${onTheRun}, keep targeting the Core. R5-D4 applies 6 ${expose}, rapidly consuming <strong class="sg-effect-text">Detonation stacks</strong>.</div></li>`);
  }
  turns.push(`<li class="sg-step"><div class="sg-step-copy"><strong>Otherwise:</strong> Follow the kill order. Once the Left Detonator Arm falls, the Core gains ${onTheRun}.</div></li>`);
  const everyTurn = `<section class="sg-panel sg-wide sg-every-turn-panel"><h3 class="sg-heading">Every Turn</h3><ul class="sg-rules">${turns.join('')}</ul></section>`;
  return setup + opening + everyTurn;
}

function strategyModifiersMatch(entry, members) {
  if (entry.always) return true;
  const memberSet = new Set((members || []).map(strategyKey));
  const any = entry.any || [];
  const all = entry.all || [];
  const none = entry.none || [];
  if (any.length && !any.some(name => memberSet.has(strategyKey(name)))) return false;
  if (all.length && !all.every(name => memberSet.has(strategyKey(name)))) return false;
  if (none.some(name => memberSet.has(strategyKey(name)))) return false;
  return !!(any.length || all.length || entry.always);
}
function strategyModifierPartHTML(assets, part) {
  if (part.text != null) return esc(part.text);
  if (part.effect) return strategyInlineEffect(assets, part.effect, part.kind, part.display || part.name);
  if (part.ability) return strategyInlineAbility(assets, part.unit || '', part.ability, part.display || part.name);
  if (part.abilityType) return strategyInlineAbilityType(assets, part.unit || '', part.abilityType);
  if (part.target) return strategyTargetBadge(part.label || part.target, part.target);
  return '';
}
function strategyModifierEntryHTML(assets, entry, kind) {
  const sourceParts = [...(entry.parts || [])];
  const leadingTarget = sourceParts[0] && sourceParts[0].target ? sourceParts.shift() : null;
  const label = leadingTarget
    ? strategyTargetBadge(entry.label || leadingTarget.label || leadingTarget.target, leadingTarget.target)
    : `<strong>${esc(entry.label || '')}</strong>`;
  const parts = sourceParts.map(part => strategyModifierPartHTML(assets, part)).join('');
  return `<div class="sg-mod-entry is-${kind}">${label}<span class="sg-mod-entry-copy">${parts}</span></div>`;
}
function strategyImportantModifiersHTML(assets, modifierData, members) {
  const tierBlocks = [];
  for (const tierData of (modifierData && Array.isArray(modifierData.tiers) ? modifierData.tiers : [])) {
    const buffs = (tierData.buffs || []).filter(entry => strategyModifiersMatch(entry, members));
    const debuffs = (tierData.debuffs || []).filter(entry => strategyModifiersMatch(entry, members));
    if (!buffs.length && !debuffs.length) continue;
    const buffHtml = buffs.length ? `<div class="sg-mod-group sg-mod-buffs"><h4>Buffs</h4>${buffs.map(entry => strategyModifierEntryHTML(assets, entry, 'buff')).join('')}</div>` : '';
    const debuffHtml = debuffs.length ? `<div class="sg-mod-group sg-mod-debuffs"><h4>Debuffs</h4>${debuffs.map(entry => strategyModifierEntryHTML(assets, entry, 'debuff')).join('')}</div>` : '';
    tierBlocks.push(`<section class="sg-mod-tier"><h4 class="sg-mod-tier-title">Tier ${Number(tierData.tier)}</h4>${buffHtml}${debuffHtml}</section>`);
  }
  if (!tierBlocks.length) return '';
  return `<section class="sg-panel sg-wide sg-important-modifiers"><h3 class="sg-heading">Important Modifiers</h3>${tierBlocks.join('')}</section>`;
}
function strategyContentHTML(assets, modifierData, teamInfo, carsonVariant) {
  const guide = carsonVariant >= 0 && carsonVariant <= 2 ? strategyGuidePanelsHTML(assets, carsonVariant) : '';
  const modifiers = strategyImportantModifiersHTML(assets, modifierData, teamInfo.members);
  if (!guide && !modifiers) return '<div class="strategy-content" aria-label="Strategy content"></div>';
  return `<div class="strategy-content strategy-guide" aria-label="Strategy content"><div class="sg-grid">${guide}${modifiers}</div></div>`;
}
function bindStrategyIconFallbacks(root) {
  root.querySelectorAll('img[data-game-icon]').forEach(img => {
    img.addEventListener('error', () => {
      let urls = [];
      try { urls = JSON.parse(img.dataset.iconUrls || '[]'); } catch (_) {}
      const current = Number(img.dataset.iconIndex || 0);
      const next = current + 1;
      if (next < urls.length) {
        img.dataset.iconIndex = String(next);
        img.src = urls[next];
      } else if (img.parentElement) {
        img.parentElement.classList.add('is-missing');
      }
    });
  });
}

function strategyHTML(units, eff, plan) {
  const def = RAID_TEAMS.find(d => d.id === strategy.teamId);
  if (!def) return '';
  const teamInfo = strategySelectedTeamInfo(units, eff, plan);
  const carsonVariant = strategyCarsonVariant(units, eff, plan);
  const carsonSelected = carsonVariant >= 0 && carsonVariant <= 2;
  const killOrder = carsonSelected ? CARSON_KILL_ORDER : DEFAULT_DROID_KILL_ORDER;
  const killOrderLabel = killOrder.map((target, i) => `${i + 1} ${STRATEGY_TARGET_POSITIONS[target].label}`).join(', ');
  const factions = RAID_TEAMS.map(d => strategyFactionHTML(d, units, eff, plan)).join('');
  const showPicker = strategy.altOpen || strategy.altClosing;
  const rowCount = strategyLayerRowCount(factions);
  return `<div class="strategy-backdrop" data-strategy-close></div>
    <div class="strategy-layout${strategy.altOpen ? ' is-selecting' : ''}${strategy.altClosing ? ' is-alt-closing' : ''}" style="--strategy-row-count:${rowCount}">
      <section class="strategy-dialog" role="dialog" aria-modal="true" aria-label="Team strategy">
        <div class="strategy-wip" role="group" aria-label="Droid kill order: ${esc(killOrderLabel)}">
          <img class="strategy-wip-base" src="/raid/targets/droids.png" alt="Two battle droids standing in front of a sealed doorway">
          <div class="strategy-kill-label" aria-hidden="true">Kill Order</div>
          ${strategyTargetMarkersHTML(killOrder)}
        </div>
        <div class="strategy-selected" aria-label="Selected team: tier and composition">
          <div class="strategy-team-preview" aria-label="Selected team's tier and members">${strategyTeamPreviewHTML(def.id, units, eff, plan)}</div>
          <div class="strategy-selected-actions"><button type="button" class="strategy-alt-toggle" data-strategy-alt-toggle aria-expanded="${strategy.altOpen ? 'true' : 'false'}">Alternative Teams</button></div>
          <button type="button" class="strategy-close" data-strategy-close aria-label="Close strategy">×</button>
        </div>
        ${strategyContentHTML(strategyAssets.data, strategyModifiers.data, teamInfo, carsonVariant)}
      </section>
      ${showPicker ? `<aside class="strategy-picker" aria-label="Choose an alternative team"><div class="strategy-picker-head"><span>CHOOSE A TEAM</span><button type="button" class="strategy-picker-back" data-strategy-alt-close>Back</button></div><div class="strategy-factions">${factions}</div></aside>` : ''}
    </div>`;
}
function strategyLayerRowCount(html) {
  return (html.match(/class="ar-entry"/g) || []).length || 1;
}

function renderStrategy() {
  const layer = refs.strategyLayer;
  if (!layer) return;
  if (layer._strategyCloseTimer) { clearTimeout(layer._strategyCloseTimer); layer._strategyCloseTimer = null; }
  if (!strategy.open || !raid.view) {
    if (!layer.hidden && layer.dataset.visible === 'true') {
      layer.dataset.visible = 'closing';
      layer.classList.remove('is-opening', 'is-alt-opening');
      layer.classList.add('is-closing');
      if (strategy.closeWithPicker) {
        layer.classList.add('is-selecting');
        const picker = layer.querySelector('.strategy-picker');
        if (picker) picker.style.setProperty('--strategy-row-count', picker.querySelectorAll('.ar-entry').length || 1);
      } else {
        layer.classList.remove('is-selecting', 'is-alt-closing');
      }
      layer.setAttribute('aria-hidden', 'true');
      layer._strategyCloseTimer = window.setTimeout(() => {
        if (strategy.open) return;
        layer.hidden = true;
        layer.classList.remove('is-closing', 'is-opening', 'is-selecting', 'is-alt-opening', 'is-alt-closing');
        layer.dataset.visible = 'false';
        layer.innerHTML = '';
        strategy.closeWithPicker = false;
        document.body.classList.remove('strategy-active');
        layer._strategyCloseTimer = null;
      }, window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 195);
    } else {
      layer.hidden = true;
      layer.classList.remove('is-closing', 'is-opening', 'is-selecting', 'is-alt-opening', 'is-alt-closing');
      layer.dataset.visible = 'false';
      document.body.classList.remove('strategy-active');
    }
    return;
  }
  const entering = layer.hidden || layer.dataset.visible !== 'true';
  const oldDialog = !entering ? layer.querySelector('.strategy-dialog') : null;
  const oldRect = oldDialog ? oldDialog.getBoundingClientRect() : null;
  ensureStrategyAssets();
  layer.hidden = false;
  layer.dataset.visible = 'true';
  layer.setAttribute('aria-hidden', 'false');
  layer.classList.remove('is-closing');
  layer.classList.toggle('is-selecting', strategy.altOpen);
  layer.classList.toggle('is-alt-opening', strategy.altEntering);
  layer.classList.toggle('is-alt-closing', strategy.altClosing);
  document.body.classList.add('strategy-active');
  layer.innerHTML = strategyHTML(raid.view.units, raid.view.eff, raid.view.plan);
  bindStrategyIconFallbacks(layer);

  const newDialog = layer.querySelector('.strategy-dialog');
  /* FLIP the dialog from its previous screen position. This is needed because
     the overlay contents are rerendered when a faction choice changes. */
  if (oldRect && newDialog && !entering) {
    const targetRect = newDialog.getBoundingClientRect();
    const dx = oldRect.left - targetRect.left;
    const dy = oldRect.top - targetRect.top;
    if (Math.abs(dx) > 1 || Math.abs(dy) > 1) {
      /* Compensate for the destination CSS transform (the left-shift state)
         before animating back to it. This makes the first frame land exactly
         on the previous position instead of overshooting on entry. */
      const targetMatrix = new DOMMatrixReadOnly(getComputedStyle(newDialog).transform);
      const startX = dx + targetMatrix.m41;
      const startY = dy + targetMatrix.m42;
      newDialog.style.transition = 'none';
      newDialog.style.transform = `translate(${startX}px, ${startY}px)`;
      void newDialog.offsetWidth;
      requestAnimationFrame(() => {
        newDialog.style.transition = '';
        newDialog.style.transform = '';
      });
    }
  }
  if (entering && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    void layer.offsetWidth;
    layer.classList.add('is-opening');
    window.setTimeout(() => layer.classList.remove('is-opening'), 300);
  }
  if (strategy.altEntering && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    void layer.offsetWidth;
    window.setTimeout(() => layer.classList.remove('is-alt-opening'), 330);
  } else {
    layer.classList.remove('is-alt-opening');
  }
  if (strategy.altClosing) {
    const picker = layer.querySelector('.strategy-picker');
    if (picker) picker.style.setProperty('--strategy-row-count', picker.querySelectorAll('.ar-entry').length || 1);
  }
}
function openStrategyAlternatives() {
  if (strategy.altCloseTimer) { clearTimeout(strategy.altCloseTimer); strategy.altCloseTimer = null; }
  if (strategy.animTimer) { clearTimeout(strategy.animTimer); strategy.animTimer = null; }
  strategy.altClosing = false;
  strategy.altOpen = true;
  strategy.altEntering = true;
  renderStrategy();
  strategy.animTimer = window.setTimeout(() => { strategy.altEntering = false; refs.strategyLayer.classList.remove('is-alt-opening'); strategy.animTimer = null; }, 340);
}
function closeStrategyAlternatives() {
  if (!strategy.altOpen || strategy.altClosing) return;
  if (strategy.animTimer) { clearTimeout(strategy.animTimer); strategy.animTimer = null; }
  strategy.altOpen = false;
  strategy.altEntering = false;
  strategy.altClosing = true;
  renderStrategy();
  if (strategy.altCloseTimer) clearTimeout(strategy.altCloseTimer);
  strategy.altCloseTimer = window.setTimeout(() => {
    strategy.altClosing = false;
    strategy.altCloseTimer = null;
    renderStrategy();
  }, window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 195);
}

function pickStrategyTeam(id, value) {
  if (!id || !RAID_TEAMS.some(d => d.id === id)) return;
  if (value === 'base') {
    raid.sel[id] = 'base';
    strategy.soloName = null;
  } else if (String(value).startsWith('solo:')) {
    const name = decodeURIComponent(String(value).slice(5));
    raid.sel[id] = `solo:${name}`;
    strategy.soloName = name;
  } else {
    const idx = Number(value);
    const ctx = altContext(id, raid.view.units, raid.view.eff, raid.view.plan);
    if (!Number.isInteger(idx) || idx < 0 || idx >= ctx.list.length) return;
    raid.sel[id] = idx;
    strategy.soloName = null;
  }
  strategy.teamId = id;
  strategy.altOpen = true;
  strategy.altClosing = false;
  strategy.altEntering = false;
  strategy.expandedFactions.add(id);
  raid.key = '';
  renderRaid();
}

const resolveDef = (d, eff) => ({ ...d, ...(d.by ? d.by[eff] : {}) });
const RAID_NAMES = [...new Set(RAID_TEAMS.flatMap(d => ['low', 'high'].flatMap(e => { const r = resolveDef(d, e); return [...r.leaders, ...r.core, ...r.alts]; })))];

const raid = { open: false, loading: false, code: null, failed: null, data: null, error: '', effort: 'high', key: '', alt: null, sel: {}, view: null };
const strategy = { open: false, altOpen: false, altClosing: false, altEntering: false, closeWithPicker: false, altCloseTimer: null, animTimer: null, teamId: null, soloName: null, expandedFactions: new Set() };
const strategyAssets = { data: null, promise: null, failed: false };
const strategyModifiers = { data: null, promise: null, failed: false };
const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function memberTier(u) {
  if (!u || !u.owned || u.stars < 4) return -1;
  if (u.gear >= 13) for (let t = MAX_TIER; t >= 2; t--) if (u.relic >= relicFor(t)) return t;
  return u.gear >= 12 ? 1 : 0;
}
const reqText = t => t <= 0 ? '4★' : t === 1 ? 'Gear 12' : 'Relic ' + relicFor(t);
function stateText(u) {
  if (!u || !u.owned) return 'Locked';
  return u.stars < 4 ? `${u.stars}★` : u.gear >= 13 ? 'R' + u.relic : 'G' + u.gear;
}
function affinityClass(name, U, def) {
  const side = String((U(name) || {}).side || (def && def.side) || 'ls').toLowerCase();
  return side === 'ds' ? 'affinity-ds' : 'affinity-ls';
}
function requirementNameHTML(name, U, def) {
  return `<strong class="req-character ${affinityClass(name, U, def)}">${esc(name)}</strong>`;
}
function tierGateHTML(tier, names, U, def) {
  const unique = [...new Set(names)];
  const relicBadge = tier >= 2 ? '<img class="req-relic-badge" src="raid/frames/relic_badge_both.png" alt="Relic">' : '';
  const level = tier === 1 ? 'Gear 12+' : reqText(tier) + (tier >= 2 ? '+' : '');
  return `<span class="tier-gate"><b>NEXT SCORE GATE — TIER ${tier}</b><span class="tier-gate-line">${relicBadge}<strong class="gate-level">${esc(level)}</strong><strong class="req-required">REQUIRED</strong><span class="gate-names">${unique.map(n => requirementNameHTML(n, U, def)).join(', ')}</span></span></span>`;
}
function hardRequirementHTML(a, U, def, members = []) {
  const groups = new Map();
  const add = (kind, level, name) => {
    const key = `${kind}:${level}`;
    if (!groups.has(key)) groups.set(key, { kind, level, names: [] });
    if (!groups.get(key).names.includes(name)) groups.get(key).names.push(name);
  };
  const explicit = new Set();
  Object.entries(a.relicRequirements || {}).forEach(([name, level]) => { explicit.add(name); add('relic', level, name); });
  Object.entries(a.gearRequirements || {}).forEach(([name, level]) => { explicit.add(name); add('gear', level, name); });
  const rosterMembers = members.length ? members : (a.members || []).filter(n => typeof n === 'string');
  rosterMembers.forEach(name => {
    if (explicit.has(name)) return;
    const tier = a.requirements && a.requirements[name] != null ? a.requirements[name] : (a.need || 0);
    if (tier >= 2) add('relic', relicFor(tier), name);
    else if (tier === 1) add('gear', 12, name);
  });
  const rows = [...groups.values()].map(g => {
    const icon = g.kind === 'relic' ? '<img class="req-relic-badge" src="raid/frames/relic_badge_both.png" alt="Relic">' : '';
    const value = g.kind === 'relic' ? `Relic ${g.level}+` : `Gear ${g.level}+`;
    return `<span class="req-line">${icon}<strong class="req-value">${value}</strong><strong class="req-required">REQUIRED</strong><span class="req-names">— ${g.names.map(n => requirementNameHTML(n, U, def)).join(', ')}</span></span>`;
  });
  return rows.length ? `<span class="critical-rule"><b>REQUIRED TO USE THIS TEAM</b>${rows.join('')}</span>` : '';
}
function combos(arr, k) {
  if (k === 0) return [[]];
  if (arr.length < k) return [];
  const [h, ...t] = arr;
  return [...combos(t, k - 1).map(c => [h, ...c]), ...combos(t, k)];
}
function evalTeam(def, units) {
  const U = n => units[n] || { name: n, owned: false };
  const tier = members => Math.min(...members.map(n => memberTier(U(n))));
  /* A character listed as a leader can also occupy a normal member slot when another
     leader is chosen. Keep core/alts first so the preferred lineup remains unchanged. */
  const pool = [...def.core, ...def.alts, ...def.leaders];
  const everyone = [...new Set([...def.leaders, ...def.core, ...def.alts])];
  if (!def.leaders.length) {                                   // every leader was taken for a one-man team
    const none = { members: [], tier: -1, rank: 0 };
    return { best: none, ideal: none, U, bench: everyone, short: true };
  }
  const idealFill = pool.filter(n => n !== def.leaders[0]).slice(0, 4);
  const all = [];
  def.leaders.forEach((leader, li) => {
    const available = pool.filter(n => n !== leader);
    combos(available, Math.min(4, available.length)).forEach(fill => {
      const members = [leader, ...fill];
      all.push({ members, tier: members.length < 5 ? -1 : tier(members), rank: li * 100 + fill.reduce((a, n) => a + pool.indexOf(n), 0) });
    });
  });
  const idealMembers = [def.leaders[0], ...idealFill];
  const ideal = all.find(c => c.members.join('|') === idealMembers.join('|')) || { members: idealMembers, tier: tier(idealMembers), rank: 0 };
  const best = all.reduce((b, c) => (c.tier > b.tier || (c.tier === b.tier && c.rank < b.rank)) ? c : b, all[0] || ideal);
  return { best, ideal, U, bench: everyone.filter(n => !best.members.includes(n)), short: best.members.length < 5 };
}

/* ---- short teams -------------------------------------------------------------------------------
   THREE_MAN: Tier 1 only. These three at Gear 12+ plus ANY two spare Gear 12+ units make a full Tier 1 team.
   SOLOS: Tier 0 only. A single Gear 13+ unit counts as a whole team (Zuckuss also needs 4 spare units).
   The planner compares every valid five-attempt combination; a split is kept only when it raises the total score. */
const TEAMS_NEEDED = 5;
const shownTier = (r, eff) => (eff === 'low' && r.tier > 0) ? r.tier - 1 : r.tier;   /* Low effort: every team plays one tier below its best */
const THREE_MAN = {
  sith: { core: ['Darth Jar Jar', 'The Ronin', 'Yoda (Dark Side Vision)'], note: '' },
};
const SOLOS = [
  { name: "Darth Vader (Duel's End)", team: 'sith' },
  { name: 'Rotta the Hutt', team: 'carson' },
  { name: '4-LOM', team: 'bh' },
  { name: 'Mara Jade Skywalker', team: 'glnr' },
  { name: 'Kleya Marki', team: 'rebels' },
  { name: 'Cassian Andor (Undercover)', team: 'rebels' },
  { name: 'Zuckuss', team: 'bh', fillers: 4 }
];
const ptsOf = t => t < 0 ? 0 : TIER_INFO[t].pts;
const keyOf = (units, n) => (units[n] && units[n].baseId) || n;
function planRaid(units, eff) {
  const defs = RAID_TEAMS.map((d, i) => ({ id: d.id, i, def: resolveDef(d, eff), skipped: !!d.only && d.only !== eff }));
  const soloKeys = new Set(SOLOS.map(s => keyOf(units, s.name)));
  const eligible = s => {
    const u = units[s.name];
    return !!(u && u.owned && u.stars >= 4 && u.gear >= 13);
  };
  const baseTier = {};
  defs.forEach(t => { baseTier[t.id] = evalTeam(t.def, units).best.tier; });

  function teamCandidates(t, excluded) {
    if (t.skipped) return [];
    const d = excluded.size ? {
      ...t.def,
      leaders: t.def.leaders.filter(n => !excluded.has(n)),
      core: t.def.core.filter(n => !excluded.has(n)),
      alts: t.def.alts.filter(n => !excluded.has(n))
    } : t.def;
    const candidates = [];
    const push = (ev, tier, compName, note, three) => {
      if (tier < 0) return;
      candidates.push({ t, ev, tier, shown: shownTier({ tier }, eff), compName: compName || '', compNote: note || '', three: three || null, removed: [...excluded] });
    };

    const generic = evalTeam(d, units);
    push(generic, generic.best.tier, '', '', null);

    /* Fixed, hand-picked five-member comps participate in the same ranking as the generated team.
       A comp is invalid when one of its members has already been committed to a solo attempt. */
    (ALT_TEAMS[t.id] || []).forEach(a => {
      if (a.altOnly || !a.members || a.members.some(m => typeof m !== 'string' || excluded.has(m))) return;
      if (a.lowTier) {
        const core = a.members;
        if (new Set(core.map(n => keyOf(units, n))).size !== core.length) return;
        const U = n => units[n] || { name: n, owned: false };
        const need = Math.max(0, a.need || 0);
        const miss = core.filter(n => {
          const u = U(n);
          const tierNeed = a.requirements && a.requirements[n] != null ? a.requirements[n] : need;
          const gearNeed = a.gearRequirements && a.gearRequirements[n];
          const relicNeed = a.relicRequirements && a.relicRequirements[n];
          return memberTier(u) < tierNeed || (gearNeed != null && (!u.owned || u.gear < gearNeed)) || (relicNeed != null && (!u.owned || u.relic < relicNeed));
        });
        const tierNames = a.tierMembers || core;
        const tier = miss.length ? -1 : Math.min(...tierNames.map(n => memberTier(U(n))));
        const cap = tier < 0 ? -1 : a.maxTier == null ? tier : Math.min(tier, a.maxTier);
        if (cap < 0 || !core.every(n => U(n).owned)) return;
        const ev = {
          U,
          best: { members: core, tier: cap, rank: 0 },
          ideal: { members: core, tier: cap, rank: 0 },
          bench: [...t.def.leaders, ...t.def.core, ...t.def.alts].filter(n => !core.includes(n)),
          short: false
        };
        const three = a.fillerCount ? { core, fill: [], minTier: a.fillerNeed == null ? 1 : a.fillerNeed, count: a.fillerCount, note: a.note } : null;
        push(ev, cap, a.name, a.note, three);
        return;
      }
      if (a.members.length !== 5) return;
      const e = altEval(a, units);
      if (!altAvail(a, e)) return;
      const ev = {
        U: e.U,
        best: { members: e.real, tier: e.cap, rank: 0 },
        ideal: { members: e.real, tier: e.cap, rank: 0 },
        bench: [...t.def.leaders, ...t.def.core, ...t.def.alts].filter(n => !e.real.includes(n)),
        short: false
      };
      push(ev, e.cap, a.name, a.note, null);
    });

    const tm = THREE_MAN[t.id];
    if (tm && generic.best.tier < 1 && !tm.core.some(n => excluded.has(n)) && tm.core.every(n => memberTier(units[n]) >= 1)) {
      if (tm.core.every(n => units[n] && units[n].owned)) {
        const ev = {
          U: generic.U,
          best: { members: tm.core, tier: 1, rank: 0 },
          ideal: { members: tm.core, tier: 1, rank: 0 },
          bench: [...t.def.leaders, ...t.def.core, ...t.def.alts].filter(n => !tm.core.includes(n)),
          short: false
        };
        push(ev, 1, '', tm.note, { ...tm, fill: [], minTier: 1, count: 2 });
      }
    }

    /* Same members can appear in the generated and named comp. Keep the higher-ranked
       presentation once, while retaining genuinely different compositions. */
    const unique = new Map();
    candidates.forEach(c => {
      const names = c.three ? c.three.core : c.ev.best.members;
      const k = `${c.tier}|${[...names].sort().join('|')}|${c.three ? 'three' : 'full'}`;
      const old = unique.get(k);
      if (!old || (c.compName && !old.compName)) unique.set(k, c);
    });
    return [...unique.values()];
  }

  const groupOptions = defs.map(t => {
    const solos = SOLOS.filter(s => s.team === t.id && eligible(s));
    const opts = [{ attempts: [], used: new Set(), score: 0, soloCount: 0 }];
    const limit = 1 << solos.length;
    for (let mask = 0; mask < limit; mask++) {
      if (!mask) {
        if (t.skipped) continue;
        const teams = teamCandidates(t, new Set());
        teams.forEach(r => {
          const members = r.three ? r.three.core : r.ev.best.members;
          const used = new Set(members.map(n => keyOf(units, n)));
          if (used.size !== members.length) return;
          const attempt = { kind: 'team', r };
          opts.push({ attempts: [attempt], used, score: ptsOf(r.shown), soloCount: 0 });
        });
        continue;
      }
      const chosen = solos.filter((s, i) => mask & (1 << i));
      const excluded = new Set(chosen.map(s => s.name));
      const variants = t.skipped ? [] : teamCandidates(t, excluded);
      const soloAttempts = chosen.map(s => ({
        kind: 'solo',
        x: { s, t, fill: [], before: baseTier[t.id], after: null }
      }));
      const soloUsed = new Set(chosen.map(s => keyOf(units, s.name)));
      if (soloUsed.size === chosen.length) {
        opts.push({ attempts: soloAttempts, used: new Set(soloUsed), score: chosen.length * ptsOf(0), soloCount: chosen.length });
        variants.forEach(r => {
          const members = r.three ? r.three.core : r.ev.best.members;
          const used = new Set([...soloUsed, ...members.map(n => keyOf(units, n))]);
          if (used.size !== soloUsed.size + members.length) return;
          const after = r.tier;
          const attempts = [
            { kind: 'team', r },
            ...soloAttempts.map(x => ({ kind: 'solo', x: { ...x.x, after } }))
          ];
          opts.push({ attempts, used, score: ptsOf(r.shown) + chosen.length * ptsOf(0), soloCount: chosen.length });
        });
      }
    }
    return opts;
  });

  let best = null;
  function finishPlan(chosen) {
    const plan = chosen.flatMap(o => o.attempts.map(x => x.kind === 'team'
      ? { kind: 'team', r: { ...x.r, three: x.r.three ? { ...x.r.three, fill: [] } : null } }
      : { kind: 'solo', x: { ...x.x, fill: [] } }));
    const used = new Set();
    plan.forEach(x => attemptMembers(x).forEach(n => used.add(keyOf(units, n))));
    const getSpares = (minTier, count) => {
      const seen = new Set();
      const pool = RAID_NAMES.filter(n => {
        const u = units[n], k = keyOf(units, n);
        if (!u || !u.owned || memberTier(u) < minTier || used.has(k) || seen.has(k)) return false;
        seen.add(k); return true;
      }).sort((a, b) => Number(soloKeys.has(keyOf(units, a))) - Number(soloKeys.has(keyOf(units, b))) || memberTier(units[a]) - memberTier(units[b]));
      if (pool.length < count) return null;
      const picked = pool.slice(0, count);
      picked.forEach(n => used.add(keyOf(units, n)));
      return picked;
    };
    /* Preserve the original priority: fill three-man teams first, then Zuckuss's four leftovers. */
    for (const x of plan) if (x.kind === 'team' && x.r.three) {
      const fill = getSpares(x.r.three.minTier, x.r.three.count);
      if (!fill) return null;
      x.r.three.fill = fill;
    }
    for (const x of plan) if (x.kind === 'solo' && x.x.s.fillers) {
      const fill = getSpares(0, x.x.s.fillers);
      if (!fill) return null;
      x.x.fill = fill;
    }

    /* Judge fallback status against the final five-attempt allocation, not just the raw roster.
       A curated team is not available here if its units have already been committed elsewhere. */
    for (const x of plan) {
      if (x.kind !== 'team' || x.r.compName || x.r.three || x.r.ev.best.members.length !== 5) continue;
      const usedElsewhere = new Set();
      plan.forEach(other => {
        if (other === x) return;
        attemptMembers(other).forEach(n => usedElsewhere.add(keyOf(units, n)));
      });
      const soloKeys = new Set(SOLOS.map(s => keyOf(units, s.name)));
      const hasReadyRecommended = (ALT_TEAMS[x.r.t.id] || []).some(a => {
        if (a.lowTier || a.altOnly || !a.members || a.members.length !== 5 || a.members.some(m => typeof m !== 'string')) return false;
        if (a.members.some(n => usedElsewhere.has(keyOf(units, n)))) return false;
        const e = altEval(a, units, { usedElsewhere, soloKeys });
        return altAvail(a, e) && new Set(e.real.map(n => keyOf(units, n))).size === 5;
      });
      if (!hasReadyRecommended) {
        x.r.compName = 'Temporary fallback';
        x.r.compNote = 'NOT RECOMMENDED. This automatically assembled lineup is a temporary stopgap, not a tested team. It may perform poorly or fail. Work toward one of the established full teams listed in the Alternative Teams tab.';
        x.r.temporaryFallback = true;
      }
    }
    return plan;
  }
  function dfs(i, used, chosen, count, score, soloCount) {
    if (count > TEAMS_NEEDED) return;
    if (i === defs.length) {
      const plan = finishPlan(chosen);
      if (!plan) return;
      const signature = plan.map(x => {
        const teamIndex = x.kind === 'team' ? x.r.t.i : x.x.t.i;
        const soloRank = x.kind === 'solo' ? 1 : 0;
        const soloPriority = x.kind === 'solo' ? SOLOS.indexOf(x.x.s) : 0;
        const compRank = x.kind === 'team' && x.r.compName
          ? (ALT_TEAMS[x.r.t.id] || []).findIndex(a => a.name === x.r.compName)
          : 50;
        return [teamIndex, soloRank, soloPriority, compRank < 0 ? 50 : compRank];
      }).sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || a[3] - b[3]).flat();
      const candidate = { plan, score, soloCount, count, signature };
      const sigBefore = (a, b) => {
        for (let j = 0; j < Math.min(a.length, b.length); j++) if (a[j] !== b[j]) return a[j] < b[j];
        return a.length < b.length;
      };
      if (!best || candidate.score > best.score ||
          (candidate.score === best.score && candidate.soloCount < best.soloCount) ||
          (candidate.score === best.score && candidate.soloCount === best.soloCount && candidate.count > best.count) ||
          (candidate.score === best.score && candidate.soloCount === best.soloCount && candidate.count === best.count && sigBefore(candidate.signature, best.signature))) {
        best = candidate;
      }
      return;
    }
    for (const option of groupOptions[i]) {
      if (count + option.attempts.length > TEAMS_NEEDED) continue;
      let conflict = false;
      for (const k of option.used) if (used.has(k)) { conflict = true; break; }
      if (conflict) continue;
      const next = new Set(used);
      option.used.forEach(k => next.add(k));
      dfs(i + 1, next, [...chosen, option], count + option.attempts.length, score + option.score, soloCount + option.soloCount);
    }
  }
  dfs(0, new Set(), [], 0, 0, 0);
  const plan = best ? best.plan : [];
  const attemptScore = x => x.kind === 'solo' ? ptsOf(0) : ptsOf(x.r.shown);
  const typeRank = x => x.kind === 'team' ? 0 : 1;
  plan.sort((a, b) => attemptScore(b) - attemptScore(a) || typeRank(a) - typeRank(b) ||
    (a.kind === 'team' ? a.r.t.i - b.r.t.i : SOLOS.indexOf(a.x.s) - SOLOS.indexOf(b.x.s)));
  return plan.slice(0, TEAMS_NEEDED);
}
function planScore(plan) {                                   // only the selected five attempts count
  const t = plan.slice(0, TEAMS_NEEDED).map(x => x.kind === 'solo' ? 0 : x.r.shown)
    .sort((a, b) => b - a);
  return { total: t.reduce((a, n) => a + ptsOf(n), 0), tiers: t };
}
const fmtNum = n => Number(n).toLocaleString();
const barTarget = (lo, hi, eff) => eff === 'high' || !hi.total ? (hi.total ? 100 : 0) : Math.round(lo.total / hi.total * 100);
function scoreHTML(lo, hi, eff) {
  const side = (key, label, d) => `<div class="sc${eff === key ? ' on' : ''}"><div class="sl">${label}</div>
    <div class="sp"><img src="raid/icon_sm.png" alt=""><span>${fmtNum(d.total)}</span></div>
    <div class="st">${d.tiers.length ? d.tiers.map(t => `<b>T${t}</b>`).join('') : '<em>no playable teams</em>'}</div>
    <div class="sn">${d.tiers.length} of ${TEAMS_NEEDED} teams</div></div>`;
  const diff = hi.total - lo.total, pct = barTarget(lo, hi, eff);
  return `<div class="score">${side('low', 'Low effort', lo)}
    <div class="sa"><svg viewBox="0 0 60 24" aria-hidden="true"><path d="M2 12h50M42 3l11 9-11 9" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg><span>${diff > 0 ? '+' + fmtNum(diff) : 'same'}</span></div>
    ${side('high', 'High effort', hi)}
    <div class="sbar" title="Selected effort as a share of High effort"><i data-to="${pct}" style="width:${raid.bar == null ? 0 : raid.bar}%"></i></div></div>`;
}

function adviceHTML(r) {
  const ev = r.ev, { best, ideal, U } = ev, p = [];
  const st = n => `${esc(n)} (${stateText(U(n))})`;
  if (r.t.skipped) return '<p>Skipped in Low effort, so it is not counted. Switch to High effort to include it.</p>';
  const rem = r.removed.map(esc).join(' & ');
  const comp = (ALT_TEAMS[r.t.id] || []).find(a => a.name === r.compName);
  const compMembers = r.three ? [...r.three.core, ...r.three.fill] : best.members;
  const hardReq = comp ? hardRequirementHTML(comp, U, r.t.def, compMembers) : '';
  if (r.temporaryFallback) p.push(`<span class="fallback-warning"><b>NOT RECOMMENDED · TEMPORARY FALLBACK</b><small>Untested lineup. It may fail; build toward a recommended team.</small></span>`);
  if (hardReq) p.push(hardReq);
  if (r.shown < r.tier) p.push(`<b>Low effort:</b> this team is deliberately played at Tier ${r.shown}, one tier below its maximum of Tier ${r.tier}.`);
  if (r.compNote && !r.temporaryFallback && !hardReq) p.push(`<i>${esc(r.compNote)}</i>`);
  if (r.three) {
    p.push(`<b>Tier 1</b> works with ${r.three.core.map(esc).join(', ')} plus two spare units at Gear 12+.`);
    const nextMembers = [...r.three.core, ...r.three.fill].filter(n => memberTier(U(n)) < 2);
    if (nextMembers.length) p.push(tierGateHTML(2, nextMembers, U, r.t.def));
  } else if (ev.short || best.tier < 0) {
    if (ev.short) p.push(`<span class="bad"><b>Not ready for Tier 0.</b></span> ${best.members.length ? `Only ${best.members.length} of 5 units are left` : 'No leader is left'}${rem ? ` since ${rem} ${r.removed.length > 1 ? 'are' : 'is'} used in a one-man team` : ''}.`);
    else {
      const bl = best.members.filter(n => memberTier(U(n)) < 0);
      p.push(`<span class="bad"><b>Not ready for Tier 0.</b></span> Needs 4★: ${bl.map(st).join(', ')}.`);
    }
  } else if (best.members.length < 5) {
    p.push(`<b>Tier ${r.tier}</b> specialist lineup: ${best.members.map(esc).join(', ')}.`);
  } else {
    if (best.members.join('|') !== ideal.members.join('|') && best.tier > ideal.tier) {
      const out = ideal.members.filter(n => !best.members.includes(n)), inn = best.members.filter(n => !ideal.members.includes(n));
      p.push(`<b>Tier ${best.tier}</b> is possible by fielding ${inn.map(esc).join(' & ')} in place of ${out.map(esc).join(' & ')}.`);
      p.push(`${out.map(st).join(', ')} ${out.length > 1 ? 'are the better picks' : 'is the better pick'} but ${out.length > 1 ? "aren't" : "isn't"} up to ${reqText(best.tier)} yet.`);
    } else p.push(`The recommended five are ready for <b>Tier ${best.tier}</b>.`);
    if (best.tier < MAX_TIER) {
      const next = best.tier + 1, lim = best.members.filter(n => memberTier(U(n)) === best.tier);
      if (lim.length) p.push(tierGateHTML(next, lim, U, r.t.def));
    }
  }
  if (rem && r.tier >= 0) p.push(`<i>${rem} ${r.removed.length > 1 ? 'are' : 'is'} used as a one-man team, so this five is built without ${r.removed.length > 1 ? 'them' : 'that unit'}.</i>`);
  return p.map(t => `<p>${t}</p>`).join('');
}
/* Frame art lives in raid/frames/: gear_1..12, relic_ls/relic_ds (outline), relic_badge_ls/ds, zeta, star_on/off.
   Gear 1-12 use the gear frame; Gear 13 (any relic level) uses the light/dark outline; Relic 1+ adds a numbered relic badge.
   Gear 13 at Relic 0 uses the same light/dark outline, with the level badge (raid/frames/level_badge.png) where the relic badge would be. */
const sideOf = (u, def) => u.side || def.side || 'ls';
function cardHTML(u, def, ic) {
  const relic = u.owned && u.gear >= 13 && u.relic >= 1;
  const side = sideOf(u, def);
  const lvl = u.owned && u.gear >= 13 && u.relic < 1;     // Gear 13, no relic yet: level badge instead
  const g13 = u.owned && u.gear >= 13;
  const fr = !u.owned ? '' : g13 ? `<img class="fr r" src="raid/frames/relic_${side}.png" alt="" onerror="this.remove()">`
    : `<img class="fr g" src="raid/frames/gear_${Math.min(12, Math.max(1, u.gear))}.png" alt="" onerror="this.remove()">`;
  const zn = u.owned && u.zetas ? u.zetas.have : 0;
  const stars = u.owned ? Array.from({ length: 7 }, (_, i) => `<img src="raid/frames/star_${i < u.stars ? 'on' : 'off'}.png" alt="">`).join('') : '';
  return `<div class="card${u.owned ? ' has' : ''}"><div class="pt">${esc(initials(u.name))}${ic[0] ? `<img src="${esc(ic[0])}" data-rest="${esc(JSON.stringify(ic.slice(1)))}" alt="" onerror="imgFail(this)">` : ''}</div>${fr}
    ${lvl ? `<span class="bd l"><img src="raid/frames/level_badge.png" alt=""><b>${u.level || ''}</b></span>` : ''}
    ${relic ? `<span class="bd r"><img src="raid/frames/relic_badge_${side}.png" alt=""><b>${u.relic}</b></span>` : ''}
    ${zn > 0 ? `<span class="bd z"><img src="raid/frames/zeta.png" alt=""><b>${zn}</b></span>` : ''}
    <div class="stars">${stars}</div></div>`;
}
const imgFail = img => {
  let rest = []; try { rest = JSON.parse(img.dataset.rest || '[]'); } catch (e) {}
  if (rest.length) { img.dataset.rest = JSON.stringify(rest.slice(1)); img.src = rest[0]; } else img.remove();
};
const initials = n => n.replace(/\(.*?\)/g, '').split(/[\s&]+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();

const tierBlock = (t, info) => `<div class="pv"><div class="badge${t < 0 ? ' off' : ''}"><img src="raid/tier_badge.png" alt=""><span class="n">${t < 0 ? '–' : t}</span></div>
        <div class="pv-r"><div class="pv-r1"><img src="raid/icon_lg.png" alt=""><span class="mult">x${info.mult == null ? '–' : info.mult}</span></div>
        <div class="pv-r2"><img src="raid/icon_sm.png" alt=""><span class="pts">${info.pts == null ? '–' : Number(info.pts).toLocaleString()}</span></div>
        <div class="pv-l">max possible per attempt</div></div></div>`;

function teamHTML(r, units, eff) {
  const def = r.t.def, ev = r.ev, U = ev.U, skipped = r.t.skipped;
  const t = skipped ? -1 : r.tier, shown = skipped ? -1 : r.shown, info = TIER_INFO[Math.max(0, shown)] || {};
  const names = r.three ? [...r.three.core, ...r.three.fill] : ev.best.members;
  const members = names.map(n => {
    const u = U(n);
    const ic = (u.icons || []);
    return `<div class="m${u.owned ? '' : ' locked'}" title="${esc(n)}: ${stateText(u)}${mt >= 0 ? ' (Tier ' + mt + ')' : ''}">
      <div style="position:relative">${cardHTML({ ...u, name: n }, def, ic)}</div>
      <div class="mn">${esc(n)}</div></div>`;
  }).join('');
  const cls = skipped ? '' : t >= 0 ? ' ok' : ' no';
  const comp = (ALT_TEAMS[r.t.id] || []).find(a => a.name === r.compName);
  const compLabel = r.temporaryFallback ? 'TEMPORARY FALLBACK · NOT RECOMMENDED' : (comp ? altDisplayName(comp) : (r.compName ? r.compName : ''));
  const threeLabel = r.three ? ` · 3-man (TIER 0–1 ONLY)` : '';
  return `<section class="team${cls}"><div class="tname">${esc(def.name)}${compLabel ? ' · ' + esc(compLabel) : ''}${threeLabel}</div>
    <div class="team-top">
      ${tierBlock(shown, info)}
      <div class="advice">${adviceHTML(r)}</div>
      <div class="team-actions">${teamActionsHTML(r.t.id)}</div>
    </div>
    <div class="crew">${members}</div></section>`;
}

function altAdviceHTML(a, e, av, eff, def) {
  const U = e.U, p = [];
  const unavailable = e.cap < 0 || e.blocked || e.low;
  const hardReq = hardRequirementHTML(a, U, def, e.real);
  if (a.temporaryFallback) p.push(`<span class="fallback-warning"><b>NOT RECOMMENDED · TEMPORARY FALLBACK</b><small>Untested lineup. It may fail; build toward a recommended team.</small></span>`);
  if (hardReq) p.push(hardReq);
  if (a.fillerCount) {
    const fillerNeed = a.fillerNeed == null ? (a.need || 0) : a.fillerNeed;
    const fillerLabel = fillerNeed >= 2 ? `Relic ${relicFor(fillerNeed)}+` : fillerNeed === 1 ? 'Gear 12+' : '4★+';
    p.push(`<span class="team-filler-note">${a.fillerCount} uncommitted spare units required · ${fillerLabel}</span>`);
  }
  if (unavailable) {
    p.push('<span class="alt-unavailable"><b>UNAVAILABLE</b> · Maximum points: <b>0</b></span>');
  } else if (e.cap < MAX_TIER && (a.maxTier == null || e.cap < a.maxTier)) {
    const lim = e.real.filter(n => memberTier(U(n)) === e.tier);
    if (lim.length) p.push(tierGateHTML(e.cap + 1, lim, U, def));
  }
  if (a.note && !a.temporaryFallback && !hardReq) p.push(`<i>${esc(a.note)}</i>`);
  return p.map(t => `<p>${t}</p>`).join('');
}
function altTeamHTML(r, units, eff, av) {
  const def = r.t.def, a = av.ctx.list[av.i], e = av.ctx.evs[av.i], U = e.U;
  const unavailable = e.cap < 0 || e.blocked || e.low;
  const shown = unavailable ? -1 : shownOf(e.cap, eff), info = unavailable ? { mult: 0, pts: 0 } : (TIER_INFO[Math.max(0, shown)] || { mult: 0, pts: 0 });
  const members = e.members.map(m => {
    if (typeof m !== 'string') {
      return `<div class="m locked" title="${esc(m.any)}: unavailable"><div style="position:relative"><div class="card"><div class="pt">?</div></div></div><div class="mn">${esc(m.any)}</div><div class="ms s-bad">Unavailable</div></div>`;
    }
    const u = U(m), mt = memberTier(u);
    const sc = mt < 0 ? 's-bad' : mt > e.cap ? 's-ahead' : 's-at';
    return `<div class="m${u.owned ? '' : ' locked'}" title="${esc(m)}: ${stateText(u)}${mt >= 0 ? ' (Tier ' + mt + ')' : ''}">
      <div style="position:relative">${cardHTML({ ...u, name: m }, def, u.icons || [])}</div>
      <div class="mn">${esc(m)}</div></div>`;
  }).join('');
  return `<section class="team${unavailable ? ' no' : ' ok'}"><div class="tname">${esc(def.name)} · ${esc(altDisplayName(a))}</div>
    <div class="team-top">
      ${tierBlock(shown, info)}
      <div class="advice">${altAdviceHTML(a, e, av, eff, def)}</div>
      <div class="team-actions">${teamActionsHTML(def.id)}</div>
    </div>
    <div class="crew">${members}</div></section>`;
}
function teamView(r, units, eff, plan) {
  const id = r.t.id;
  if (r.t.skipped || !ALT_TEAMS[id]) return teamHTML(r, units, eff);
  const ctx = altContext(id, units, eff, plan), sel = pickedSel(id, ctx);
  if (typeof sel === 'number') return altTeamHTML(r, units, eff, { ctx, i: sel });
  if (typeof sel === 'string' && sel.startsWith('solo:')) {
    const name = sel.slice(5);
    const i = ctx.list.findIndex(a => a.altOnly && a.members && a.members.includes(name));
    if (i >= 0) return altTeamHTML(r, units, eff, { ctx, i });
  }
  if (sel === 'solo' && ctx.solos.length) {
    const name = ctx.solos[0].s.name;
    const i = ctx.list.findIndex(a => a.altOnly && a.members && a.members.includes(name));
    if (i >= 0) return altTeamHTML(r, units, eff, { ctx, i });
  }
  return teamHTML(r, units, eff);
}
function soloInnerHTML(x, units) {
  const s = x.s, u = units[s.name], side = (RAID_TEAMS.find(d => d.id === s.team) || {}).side;
  const teamName = x.t.def.name;
  const p = [`<b>Tier 0 only</b> as a one-man attempt: ${esc(soloDisplayName(s))} (${stateText(u)}) counts as a full team at Gear 13+. <b>R5 is recommended</b> if you don't want to remod.`];
  if (s.fillers) p.push(`Needs ${s.fillers} leftover raid units that aren't used in any other attempt; recommended: ${x.fill.map(n => esc(n)).join(', ')}.`);
  p.push(x.after == null ? `The remaining ${esc(teamName)} lineup is not selected as a separate attempt.`
    : x.after < 0 ? `${esc(teamName)} cannot field a full team without this unit.`
    : `${esc(teamName)} is also fielded without this unit at Tier ${x.after}.`);
  return `<div class="team-top">
      ${tierBlock(0, TIER_INFO[0])}
      <div class="advice">${p.map(t => `<p>${t}</p>`).join('')}</div>
      <div class="team-actions">${teamActionsHTML(s.team, s.name)}</div>
    </div>
    <div class="crew"><div class="m" title="${esc(s.name)}: ${stateText(u)}"><div style="position:relative">${cardHTML({ ...u, name: s.name }, { side }, u.icons || [])}</div><div class="mn">${esc(s.name)}</div></div>${x.fill.map(n => { const f = units[n]; return `<div class="m" title="${esc(n)}: ${stateText(f)} (leftover)"><div style="position:relative">${cardHTML({ ...f, name: n }, { side }, f.icons || [])}</div><div class="mn">${esc(n)}</div></div>`; }).join('')}</div>`;
}
function soloHTML(x, units) {
  const teamName = x.t.def.name;
  return `<section class="team ok"><div class="tname">${esc(teamName)} · Solo: ${esc(x.s.name)}</div>${soloInnerHTML(x, units)}</section>`;
}
const RAID_PLAN_CACHE = new WeakMap();
function getRaidPlans(units) {
  let plans = RAID_PLAN_CACHE.get(units);
  if (!plans) {
    plans = { low: planRaid(units, 'low'), high: planRaid(units, 'high') };
    RAID_PLAN_CACHE.set(units, plans);
  }
  return plans;
}
let raidViewCache = { units: null, selectionKey: null, currentEffort: null, fragments: new Map() };
function resetRaidViewCache() {
  raidViewCache = { units: null, selectionKey: null, currentEffort: null, fragments: new Map() };
}

function renderRaid() {
  const acc = state.accounts[state.active];
  refs.raidBtn.disabled = !acc;
  refs.raidBtn.classList.toggle('on', raid.open && !!acc);
  refs.raidBtn.title = acc ? '' : 'Save a Main or Alt account first';
  refs.raidNote.textContent = acc ? `${cap(state.active)}: ${acc.name}` : 'Save a Main or Alt account to check raid readiness.';
  const show = raid.open && !!acc;
  refs.raidBox.hidden = !show;
  if (!show) { raid.key = ''; raid.alt = null; resetRaidViewCache(); renderAlt(); renderStrategy(); return; }
  if (raid.code !== acc.code && raid.failed !== acc.code && !raid.loading) loadRaid(acc.code);
  const key = [acc.code, raid.effort, raid.loading, raid.error, raid.data ? 1 : 0, JSON.stringify(raid.sel)].join('|');
  if (key === raid.key) { renderAlt(); renderStrategy(); return; }
  raid.key = key;
  if (raid.loading || !raid.data) {
    resetRaidViewCache();
    refs.raidBox.innerHTML = `<div class="raid-msg${raid.error ? ' err' : ''}">${esc(raid.error || 'Loading roster...')}</div>`;
    renderAlt();
    renderStrategy();
    return;
  }
  const units = raid.data.units, eff = raid.effort;
  const { low: planLow, high: planHigh } = getRaidPlans(units);
  const sLow = planScore(planLow), sHigh = planScore(planHigh);
  const plan = eff === 'low' ? planLow : planHigh;
  raid.view = { plan, eff, units };
  const selectionKey = JSON.stringify(raid.sel);
  if (raidViewCache.units !== units || raidViewCache.selectionKey !== selectionKey) {
    raidViewCache = { units, selectionKey, currentEffort: null, fragments: new Map() };
  }
  if (raidViewCache.currentEffort && raidViewCache.currentEffort !== eff) {
    const outgoing = document.createDocumentFragment();
    while (refs.raidBox.firstChild) outgoing.appendChild(refs.raidBox.firstChild);
    raidViewCache.fragments.set(raidViewCache.currentEffort, outgoing);
  }
  const cachedView = raidViewCache.fragments.get(eff);
  if (cachedView) {
    refs.raidBox.replaceChildren(cachedView);
    raidViewCache.fragments.delete(eff);
    const bar = refs.raidBox.querySelector('.sbar i');
    if (bar) {
      const from = raid.bar == null ? 0 : raid.bar;
      const to = +bar.dataset.to;
      bar.style.width = from + '%';
      requestAnimationFrame(() => requestAnimationFrame(() => { bar.style.width = to + '%'; }));
      raid.bar = to;
    }
  } else {
    const teams = plan.map(x => x.kind === 'solo' ? soloHTML(x.x, units) : teamView(x.r, units, eff, plan)).join('');
    const um = raid.data.unmatched || [];
    refs.raidBox.innerHTML = `<div class="raid-head">
      ${scoreHTML(sLow, sHigh, eff)}
      <div class="effort" role="group" aria-label="Effort level"><button type="button" data-eff="low" class="${eff === 'low' ? 'on' : ''}" title="Skips the Mandalorian squad; Carson runs his pre-Mando team">LOW EFFORT</button><button type="button" data-eff="high" class="${eff === 'high' ? 'on' : ''}" title="Mandalorian GL squad plus Carson's Mando team">HIGH EFFORT</button></div></div>
      ${teams}
      <div class="legend"><span><i style="--c:var(--accent)"></i>Ahead of team tier</span><span><i style="--c:var(--accent2)"></i>At team tier (limits the next tier)</span><span><i style="--c:var(--err)"></i>Not ready</span><span>Badge numbers: purple = zetas applied, round = relic level</span></div>
      ${raid.data.zetaData === false ? '<div class="warn">Zeta data could not be loaded, so zetas are not shown.</div>' : ''}
      ${um.length ? `<div class="warn">Could not match these names to game units: ${um.map(esc).join(', ')}</div>` : ''}`;
    const bar = refs.raidBox.querySelector('.sbar i');
    if (bar) {
      const to = +bar.dataset.to;
      requestAnimationFrame(() => requestAnimationFrame(() => { bar.style.width = to + '%'; }));
      raid.bar = to;
    }
  }
  raidViewCache.currentEffort = eff;
  renderAlt();
  renderStrategy();
}
async function loadRaid(code) {
  raid.loading = true; raid.code = code; raid.error = ''; raid.data = null; raid.alt = null; raid.sel = {}; raid.view = null; renderRaid();
  try {
    const qs = RAID_NAMES.map(n => 'n=' + encodeURIComponent(n)).join('&');
    const res = await fetch(`/api/raid/${code}?${qs}`);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || `Server error (${res.status}).`);
    raid.data = body; raid.failed = null;
  } catch (e) {
    raid.error = e.message === 'Failed to fetch' ? 'Could not reach the server. Is app.py running?' : e.message;
    raid.failed = code; raid.code = null;
  }
  raid.loading = false; renderRaid();
}
function onRaidBtn() {
  raid.open = !raid.open;
  if (raid.open) { raid.failed = null; raid.error = ''; }
  renderRaid();
}
function setEffort(e) { raid.effort = e; renderRaid(); }

/* =====================================================================
   STAR FIELD (canvas behind everything): twinkle, slow drift, rare shooting stars
   ===================================================================== */
const SKY = { count: 520, colors: ['#ffffff', '#fff1cf', '#cfdcff'], twinkle: .35, drift: 7, shoot: .03, size: [.3, 1.4] };
const sky = document.getElementById('sky'), sctx = sky.getContext('2d');
const REDUCED = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let stars = [], shoots = [], W = 0, H = 0, lastT = 0;

function sizeSky() {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  W = window.innerWidth; H = window.innerHeight;
  sky.width = W * dpr; sky.height = H * dpr; sky.style.width = W + 'px'; sky.style.height = H + 'px';
  sctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
function seedSky() {
  const n = Math.round(SKY.count * Math.max(.5, Math.min(1.5, (W * H) / (1440 * 900))));
  stars = []; shoots = [];
  for (let i = 0; i < n; i++) {
    stars.push({
      x: Math.random() * W, y: Math.random() * H,
      r: SKY.size[0] + Math.pow(Math.random(), 2.2) * (SKY.size[1] - SKY.size[0]),
      c: SKY.colors[(Math.random() * SKY.colors.length) | 0],
      p: Math.random() * 6.283, s: .4 + Math.random() * 1.8, d: .3 + Math.random() * .7
    });
  }
}
function drawSky(now) {
  const dt = Math.min(.05, (now - lastT) / 1000 || 0); lastT = now;
  const t = now / 1000;
  sctx.clearRect(0, 0, W, H);
  for (const s of stars) {
    if (SKY.drift && !REDUCED) { s.x -= SKY.drift * s.d * dt; if (s.x < -2) s.x += W + 4; }
    const a = (1 - SKY.twinkle) + SKY.twinkle * (.5 + .5 * Math.sin(t * s.s + s.p));
    sctx.globalAlpha = a * (.35 + .65 * s.d);
    sctx.fillStyle = s.c;
    if (s.r < .9) sctx.fillRect(s.x, s.y, s.r * 1.4, s.r * 1.4);
    else { sctx.beginPath(); sctx.arc(s.x, s.y, s.r, 0, 6.283); sctx.fill(); }
    if (s.r > 1.45) { sctx.globalAlpha *= .5; sctx.fillRect(s.x - s.r * 3, s.y - .4, s.r * 6, .8); sctx.fillRect(s.x - .4, s.y - s.r * 3, .8, s.r * 6); }
  }
  if (!REDUCED && Math.random() < SKY.shoot * dt) {
    const sp = 500 + Math.random() * 400, ang = (20 + Math.random() * 25) * Math.PI / 180;
    shoots.push({ x: Math.random() * W, y: Math.random() * H * .5, vx: -Math.cos(ang) * sp, vy: Math.sin(ang) * sp, l: .9 });
  }
  for (let i = shoots.length - 1; i >= 0; i--) {
    const m = shoots[i];
    m.x += m.vx * dt; m.y += m.vy * dt; m.l -= dt;
    if (m.l <= 0) { shoots.splice(i, 1); continue; }
    const a = Math.min(1, m.l / .4), tx = m.x - m.vx * .18, ty = m.y - m.vy * .18;
    const g = sctx.createLinearGradient(m.x, m.y, tx, ty);
    g.addColorStop(0, `rgba(255,255,255,${a})`); g.addColorStop(1, 'rgba(255,255,255,0)');
    sctx.globalAlpha = 1; sctx.strokeStyle = g; sctx.lineWidth = 1.4;
    sctx.beginPath(); sctx.moveTo(m.x, m.y); sctx.lineTo(tx, ty); sctx.stroke();
  }
  sctx.globalAlpha = 1;
}
function loop(now) { drawSky(now); requestAnimationFrame(loop); }
window.addEventListener('resize', () => { sizeSky(); seedSky(); if (REDUCED) drawSky(performance.now()); });

sizeSky(); seedSky();
mount();
if (REDUCED) drawSky(performance.now()); else requestAnimationFrame(loop);