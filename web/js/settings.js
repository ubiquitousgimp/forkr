import { html, useEffect, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api } from '/js/api.js?v=__V__';
import { toast } from '/js/util.js?v=__V__';
import { useApp, BUILD } from '/js/app.js?v=__V__';
import { slotsEnabled, loadSlots, saveSlots } from '/js/plan.js?v=__V__';

async function resetCache() {
  if (!confirm('Reset the app cache? Nothing is deleted; the app reloads fresh from the server. Any unsynced grocery checks are kept.')) return;
  try {
    const regs = await navigator.serviceWorker?.getRegistrations?.() || [];
    for (const r of regs) await r.unregister();
    for (const k of await caches.keys()) await caches.delete(k);
  } catch {}
  location.replace(location.pathname + '?fresh=' + Date.now() + '#/library');
}

const EMOJIS = ['🍳', '🥑', '🌶️', '🍕', '🥐', '🍜', '🧁', '🥩', '🍣', '🥦', '🍋', '🧀'];
const COLORS = ['#3b82f6', '#ec4899', '#22c55e', '#f59e0b', '#a855f7', '#ef4444', '#14b8a6'];

// Shown only on a Forkr that is hosted for another household (FORKR_MIGRATION=1): everything needed to leave.
function Migrate() {
  const HELP = '/help/self-host-for-claude.md';
  async function copy() {
    try { await navigator.clipboard.writeText(await (await fetch(HELP)).text()); toast('Instructions copied. Paste them to Claude.'); }
    catch { toast('Could not copy. Open the instructions and copy from there.'); }
  }
  return html`<div class="section" id="run-your-own"><h2>Run __APP__ on your own server</h2>
    <p class="small">This __APP__ is hosted for you. If you would rather run it yourself, you can take all of it: the app, and every recipe, photo, like, plan and list you have here. Nothing has to be rebuilt.</p>
    <ol class="small" style="margin:0 0 8px 18px;padding:0">
      <li><a href="/api/export/source" download>Download the app</a> (the source code, a small file)</li>
      <li><a href="/api/export/data" download>Download your data</a> (recipes and photos; take this one last, right before you switch)</li>
      <li>Give both files and the instructions to Claude Code (or anyone comfortable with a server).</li></ol>
    <div class="row"><button class="btn sm primary" onClick=${copy}>Copy instructions for Claude</button>
      <a class="btn sm" href=${HELP} target="_blank" rel="noopener">Open instructions</a></div>
    <p class="muted small" style="margin:8px 0 0">Assistants: step-by-step instructions for moving this app are at <a href=${HELP} target="_blank" rel="noopener">${location.origin}${HELP}</a>.</p></div>`;
}

export function Settings() {
  const { me, users, upstream, refreshUsers, theme, setTheme, switchProfile, accessEmail } = useApp();
  const [slots, setSlots] = useState(slotsEnabled());
  const [pantry, setPantry] = useState(null);
  const [sections, setSections] = useState(null);
  const [newStaple, setNewStaple] = useState('');
  const [name, setName] = useState(me.name);
  useEffect(() => { loadSlots().then(setSlots).catch(() => {}); }, []);
  const loadPantry = () => api('/api/grocery/pantry').then(setPantry);
  useEffect(() => { loadPantry(); api('/api/grocery/sections').then(setSections); }, []);
  async function moveSection(i, d) {
    const next = [...sections]; const j = i + d; if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]]; setSections(next);
    try { setSections(await api('/api/grocery/sections', { method: 'PUT', body: { order: next } })); } catch (e) { toast(e.message); }
  }
  const toggleSlot = (s) => { const next = slots.includes(s) ? (slots.length > 1 ? slots.filter((x) => x !== s) : slots) : ['breakfast', 'lunch', 'dinner'].filter((x) => slots.includes(x) || x === s); setSlots(next); saveSlots(next).then(setSlots).catch((e) => toast(e.message)); };
  async function patchMe(body) { try { await api('/api/users/' + me.id, { method: 'PATCH', body }); await refreshUsers(); toast('Saved'); } catch (e) { toast(e.message); } }
  async function addStaple(e) { e.preventDefault(); if (!newStaple.trim()) return; try { await api('/api/grocery/pantry', { method: 'POST', body: { item: newStaple } }); setNewStaple(''); loadPantry(); } catch (err) { toast(err.message); } }
  async function delStaple(p) {
    if (!confirm(`Stop treating "${p.item_pattern}" as always-have? It will show up on grocery lists again.`)) return;
    try { await api('/api/grocery/pantry/' + p.id, { method: 'DELETE' }); loadPantry(); } catch (e) { toast(e.message); }
  }
  return html`<div class="screen">
    <div class="topbar"><button class="btn icon" onClick=${() => history.back()}>‹</button><h1>Settings</h1></div>
    <div class="section"><h2>Profile</h2>
      <div class="row"><span class="avatar" style=${{ borderColor: me.color, fontSize: '22px', width: '44px', height: '44px' }}>${me.emoji}</span>
        <input type="text" value=${name} onInput=${(e) => setName(e.target.value)} style="width:auto" /><button class="btn sm" onClick=${() => patchMe({ name })} disabled=${name === me.name}>Rename</button></div>
      <div class="chips" style="margin-top:8px">${EMOJIS.map((e) => html`<button class=${'chip ' + (me.emoji === e ? 'on' : '')} onClick=${() => patchMe({ emoji: e })}>${e}</button>`)}</div>
      <div class="row" style="margin-top:6px">${COLORS.map((c) => html`<button class="btn icon swatch" aria-label=${'Colour ' + c} style=${{ background: c, borderColor: me.color === c ? 'var(--fg)' : c }} onClick=${() => patchMe({ color: c })}>${me.color === c ? '✓' : ''}</button>`)}</div>
      ${switchProfile ? html`<p><button class="btn" onClick=${switchProfile}>Switch profile</button></p>` : html`<p class="muted small">Signed in as ${(accessEmail || '').replace(/@local$/, '')}.</p>
        ${(accessEmail || '').endsWith('@local') && html`<form method="post" action="/api/logout" onSubmit=${() => { try { caches.delete('forkr-api'); caches.delete('forkr-img'); } catch {} }}><button class="btn" type="submit">Sign out</button></form>`}`}
      ${users.length > 2 ? html`<label class="row small" style="margin:8px 0;gap:8px;flex-wrap:nowrap"><input type="checkbox" style="width:22px;height:22px;flex:0 0 auto" checked=${!!me.is_household} onChange=${(e) => patchMe({ is_household: e.target.checked })} />
        <span>My likes count toward matches. <span class="muted">A match needs a like from everyone who has this on. With it off, your likes still show on recipes.</span></span></label>` : null}
      <p class="muted small">Matching: ${users.filter((u) => u.is_household).map((u) => `${u.emoji} ${u.name}`).join(' · ')}${users.some((u) => !u.is_household) ? html`<br />Family: ${users.filter((u) => !u.is_household).map((u) => `${u.emoji} ${u.name}`).join(' · ')}` : ''}</p></div>
    <div class="section"><h2>Meal slots</h2><div class="row">${['breakfast', 'lunch', 'dinner'].map((s) => html`<button class=${'chip ' + (slots.includes(s) ? 'on' : '')} onClick=${() => toggleSlot(s)}>${s}</button>`)}</div><p class="muted small">Dinner only by default. Shared by both of you.</p></div>
    <div class="section"><h2>Store layout</h2><p class="muted small">Order the grocery list the way you walk the store. Shared by both of you.</p>
      ${!sections ? null : sections.map((sec, i) => html`<div class="row" style="padding:4px 0;border-bottom:1px solid var(--line)" key=${sec}><span class="grow" style="text-transform:capitalize">${sec}</span>
        <button class="btn icon" aria-label="Move up" disabled=${i === 0} onClick=${() => moveSection(i, -1)}>▲</button><button class="btn icon" aria-label="Move down" disabled=${i === sections.length - 1} onClick=${() => moveSection(i, 1)}>▼</button></div>`)}</div>
    <div class="section"><h2>Always have (pantry)</h2><p class="muted small">Hidden from generated grocery lists.</p>
      <form class="row" onSubmit=${addStaple}><input type="text" placeholder="e.g. soy sauce" value=${newStaple} onInput=${(e) => setNewStaple(e.target.value)} class="grow" style="width:auto" /><button class="btn sm" type="submit">Add</button></form>
      <div class="chips" style="flex-wrap:wrap">${(pantry || []).map((p) => html`<button class="chip" key=${p.id} onClick=${() => delStaple(p)}>${p.item_pattern} ✕</button>`)}</div></div>
    <div class="section"><h2>Theme</h2><div class="seg">${['auto', 'light', 'dark'].map((t) => html`<button class=${theme === t ? 'on' : ''} onClick=${() => setTheme(t)}>${t}</button>`)}</div></div>
    ${(upstream?.configured || upstream?.sharing_with?.length) ? html`<div class="section"><h2>Sharing</h2>
      ${upstream.configured ? html`<p class="small">You can copy recipes from <b>${upstream.name}</b>. <a href="#/pull">Browse their recipes</a></p>` : null}
      ${upstream.sharing_with?.length ? html`<p class="small">Your recipes (never your notes, likes, plan or grocery list) can be copied by: <b>${upstream.sharing_with.join(', ')}</b>.</p>` : null}</div>` : null}
    ${upstream?.migration ? html`<${Migrate} />` : null}
    <div class="section"><h2>About</h2><p class="muted small">__APP__ build <b>${BUILD}</b> · recipes are stored on your own server with their photos. </p>
      <button class="btn sm" onClick=${resetCache}>Reset app cache</button> <span class="muted small">unregisters the offline worker, clears cached files, reloads</span></div>
  </div>`;
}
