from pathlib import Path

path = Path('/mnt/data/raid_hub_animation_work/index.html')
s = path.read_text()

old_css = """.ar-group .ar:last-child { margin-bottom: 8px; }
@media (prefers-reduced-motion: reduce) { .ar.suboptimal, .ar.recommended { animation: none; } .ar.suboptimal { border-color: #ff9d2e; box-shadow: 0 0 0 3px rgba(255,157,46,.3); } }
"""
new_css = """.ar-group .ar:last-child { margin-bottom: 8px; }
/* Alternative-team panel: a holographic lift-in, with each candidate arriving in sequence. */
.ar-entry { min-width: 0; }
.altpanel.is-opening {
  animation: altPanelRise 390ms cubic-bezier(.16, 1, .3, 1) both;
  transform-origin: 50% 100%;
  will-change: transform, opacity, filter;
}
.altpanel.is-opening .ap-top,
.altpanel.is-opening .ap-guide {
  animation: altPanelHeaderIn 360ms cubic-bezier(.16, 1, .3, 1) both;
}
.altpanel.is-opening .ap-top { animation-delay: 45ms; }
.altpanel.is-opening .ap-guide { animation-delay: 85ms; }
.altpanel.is-opening .ar-entry {
  animation: altTeamRise 390ms cubic-bezier(.16, 1, .3, 1) both;
  animation-delay: calc(95ms + var(--row-index, 0) * 34ms);
}
.altpanel.is-closing {
  pointer-events: none;
  animation: altPanelSink 285ms cubic-bezier(.4, 0, 1, 1) both;
  transform-origin: 50% 100%;
  will-change: transform, opacity, filter;
}
.altpanel.is-closing .ar-entry {
  animation: altTeamSink 170ms ease-in both;
  animation-delay: calc((var(--alt-row-count, 1) - var(--row-index, 0)) * 11ms);
}
@keyframes altPanelRise {
  0% { opacity: 0; transform: translate3d(0, 34px, 0) scale(.975); filter: blur(7px); }
  65% { opacity: 1; filter: blur(0); }
  100% { opacity: 1; transform: translate3d(0, 0, 0) scale(1); filter: blur(0); }
}
@keyframes altPanelSink {
  0% { opacity: 1; transform: translate3d(0, 0, 0) scale(1); filter: blur(0); }
  100% { opacity: 0; transform: translate3d(0, 26px, 0) scale(.98); filter: blur(5px); }
}
@keyframes altPanelHeaderIn {
  0% { opacity: 0; transform: translate3d(0, 12px, 0); }
  100% { opacity: 1; transform: translate3d(0, 0, 0); }
}
@keyframes altTeamRise {
  0% { opacity: 0; transform: translate3d(0, 17px, 0) scale(.985); filter: blur(3px); }
  100% { opacity: 1; transform: translate3d(0, 0, 0) scale(1); filter: blur(0); }
}
@keyframes altTeamSink {
  0% { opacity: 1; transform: translate3d(0, 0, 0) scale(1); }
  100% { opacity: 0; transform: translate3d(0, 9px, 0) scale(.985); }
}
@media (prefers-reduced-motion: reduce) {
  .ar.suboptimal, .ar.recommended { animation: none; }
  .ar.suboptimal { border-color: #ff9d2e; box-shadow: 0 0 0 3px rgba(255,157,46,.3); }
  .altpanel.is-opening, .altpanel.is-closing,
  .altpanel.is-opening .ap-top, .altpanel.is-opening .ap-guide,
  .altpanel.is-opening .ar-entry, .altpanel.is-closing .ar-entry { animation: none !important; }
  .ar-entry { opacity: 1 !important; transform: none !important; filter: none !important; }
}
"""
if old_css not in s:
    raise SystemExit('CSS insertion point not found')
s = s.replace(old_css, new_css, 1)

old_func = """function altPanelHTML(id, units, eff, plan) {
  const def = RAID_TEAMS.find(d => d.id === id), ctx = altContext(id, units, eff, plan), sel = pickedSel(id, ctx);
  const mainRows = ctx.list.map((a, i) => ({ a, i })).filter(x => !x.a.lowTier)
    .map(x => altRowHTML(def, x.a, ctx.evs[x.i], x.i, sel === x.i, eff, units, ctx)).join('');
  const low = ctx.list.map((a, i) => ({ a, i })).filter(x => x.a.lowTier);
  const lowRows = low.map(x => altRowHTML(def, x.a, ctx.evs[x.i], x.i, sel === x.i, eff, units, ctx)).join('');
  const lowSelected = typeof sel === 'number' && !!ctx.list[sel] && !!ctx.list[sel].lowTier;
  const specialist = low.length ? `<details class="ar-group"${lowSelected ? ' open' : ''}><summary><span>Tier 0–1 specialist teams</span><span>${low.length} options</span></summary>${lowRows}</details>` : '';
  const soloBest = ctx.auto === 'solo' && ctx.basePts >= ctx.mx;
  const soloRows = ctx.solos.map(x => soloRowHTML(x, sel === 'solo', def, units, soloBest)).join('');
  const rows = soloBest ? `${soloRows}${mainRows}${specialist}` : `${mainRows}${specialist}${soloRows}`;
  return `<div class="ap-top">${esc(def.name)} <span>· choose between the teams</span><button type="button" class="ap-x" data-alt-x aria-label="Close">×</button></div>
    <div class="ap-guide"><b>The first team listed is the easiest squad to score with.</b> Teams in Tier 0–1 specialists only work for Tier 0 and Tier 1; they cannot score above Tier 1.</div>${rows}`;
}
function renderAlt() {
  const p = refs.altPanel, v = raid.view, mountEl = document.getElementById('mount');
  const entry = v && raid.alt && v.plan.find(x =>
    (x.kind === 'team' && x.r.t.id === raid.alt.id) ||
    (x.kind === 'solo' && x.x.s.team === raid.alt.id));
  const show = !!(raid.open && raid.data && !raid.loading && entry && ALT_TEAMS[raid.alt.id]);
  p.hidden = !show;
  mountEl.classList.toggle('alt-open', show);
  if (!show) { if (!(raid.open && raid.data)) raid.alt = null; return; }
  const st = p.scrollTop;
  p.innerHTML = altPanelHTML(raid.alt.id, v.units, v.eff, v.plan);
  p.scrollTop = st;
}
"""
new_func = """function altPanelHTML(id, units, eff, plan) {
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
  return `<div class="ap-top">${esc(def.name)} <span>· choose between the teams</span><button type="button" class="ap-x" data-alt-x aria-label="Close">×</button></div>
    <div class="ap-guide"><b>The first team listed is the easiest squad to score with.</b> Teams in Tier 0–1 specialists only work for Tier 0 and Tier 1; they cannot score above Tier 1.</div>${rows}`;
}
function renderAlt() {
  const p = refs.altPanel, v = raid.view, mountEl = document.getElementById('mount');
  const entry = v && raid.alt && v.plan.find(x =>
    (x.kind === 'team' && x.r.t.id === raid.alt.id) ||
    (x.kind === 'solo' && x.x.s.team === raid.alt.id));
  const show = !!(raid.open && raid.data && !raid.loading && entry && ALT_TEAMS[raid.alt.id]);
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  if (!show) {
    if (p._altCloseTimer) { clearTimeout(p._altCloseTimer); p._altCloseTimer = null; }
    if (!p.hidden && p.dataset.visible === 'true') {
      p.dataset.visible = 'closing';
      p.classList.remove('is-opening');
      p.classList.add('is-closing');
      p.setAttribute('aria-hidden', 'true');
      const finishClose = () => {
        if (raid.alt && raid.open && raid.data && !raid.loading) return;
        p.hidden = true;
        p.classList.remove('is-closing', 'is-opening');
        p.dataset.visible = 'false';
        p.dataset.altId = '';
        p.innerHTML = '';
        mountEl.classList.remove('alt-open');
        p._altCloseTimer = null;
      };
      p._altCloseTimer = window.setTimeout(finishClose, reducedMotion ? 0 : 340);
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
    const total = 470 + Math.max(0, count - 1) * 34;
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
"""
if old_func not in s:
    raise SystemExit('JS replacement block not found')
s = s.replace(old_func, new_func, 1)

path.write_text(s)
print('Updated', path, 'bytes=', path.stat().st_size)
