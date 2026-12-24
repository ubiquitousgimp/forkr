import { html, useCallback, useEffect, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api, qs } from '/js/api.js?v=__V__';
import { Empty, Spinner, minutes, toast, nav, todayISO, mondayOf, addDays, fmtDate, useRefresh } from '/js/util.js?v=__V__';
import { useApp } from '/js/app.js?v=__V__';
import { useEvents } from '/js/deck.js?v=__V__';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const SLOTS = ['breakfast', 'lunch', 'dinner'];
// Meal slots are a shared household setting (server), mirrored in localStorage so the first paint is right.
export const slotsEnabled = () => { try { return JSON.parse(localStorage.getItem('forkr.slots') || '["dinner"]'); } catch { return ['dinner']; } };
export async function loadSlots() {
  const s = await api('/api/plan/slots');
  localStorage.setItem('forkr.slots', JSON.stringify(s));
  return s;
}
export async function saveSlots(s) {
  const saved = await api('/api/plan/slots', { method: 'PUT', body: { slots: s } });
  localStorage.setItem('forkr.slots', JSON.stringify(saved));
  return saved;
}

// Bottom sheet: put `recipe` on a day. Used from detail, deck (after a match), and matches.
export function PlanSheet({ recipe, onClose, week: initialWeek }) {
  const [week, setWeek] = useState(initialWeek || mondayOf(todayISO()));
  const [slot, setSlot] = useState('dinner');
  const [servings, setServings] = useState(recipe.servings || 4);
  const [plan, setPlan] = useState(null);
  const [slots, setSlots] = useState(slotsEnabled());
  useEffect(() => { loadSlots().then((s) => { setSlots(s); if (!s.includes(slot)) setSlot(s[s.length - 1]); }).catch(() => {}); }, []);
  useEffect(() => { api('/api/plan' + qs({ week })).then(setPlan).catch((e) => toast(e.message)); }, [week]);
  async function put(day) {
    try {
      await api('/api/plan/entries', { method: 'PUT', body: { week_start: week, day, slot, recipe_id: recipe.id, servings } });
      toast(`Planned for ${DAYS[day]} ${slot}`); onClose(true);
    } catch (e) { toast(e.message); }
  }
  const today = todayISO();
  return html`<div class="sheet" onClick=${() => onClose(false)}><div class="panel" onClick=${(e) => e.stopPropagation()}>
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">Plan “${recipe.title}”</h2><button class="btn icon" onClick=${() => onClose(false)}>✕</button></div>
    <div class="row" style="margin:10px 0"><button class="btn sm" onClick=${() => setWeek(addDays(week, -7))}>‹</button><b class="grow" style="text-align:center">Week of ${fmtDate(week, { month: 'short', day: 'numeric' })}</b><button class="btn sm" onClick=${() => setWeek(addDays(week, 7))}>›</button></div>
    <div class="row" style="margin-bottom:10px">
      ${slots.length > 1 && html`<div class="seg">${slots.map((s) => html`<button class=${slot === s ? 'on' : ''} onClick=${() => setSlot(s)}>${s}</button>`)}</div>`}
      <span class="muted small">Servings</span><div class="stepper"><button onClick=${() => setServings(Math.max(1, servings - 1))}>−</button><span>${servings}</span><button onClick=${() => setServings(servings + 1)}>+</button></div></div>
    ${!plan ? html`<${Spinner} />` : html`<div class="week">${plan.days.map((d) => html`<button class=${'day ' + (d.date === today ? 'today' : '')} style="text-align:left" onClick=${() => put(d.day)} disabled=${d.date < today}>
        <h3><span>${DAYS[d.day]} <span class="muted small">${fmtDate(d.date, { month: 'short', day: 'numeric' })}</span></span><span class="muted small">${d.entries.filter((e) => e.slot === slot).map((e) => e.title || e.label).join(', ') || '—'}</span></h3></button>`)}</div>`}
  </div></div>`;
}

function AddSheet({ week, day, slot, onClose }) {
  const [q, setQ] = useState('');
  const [res, setRes] = useState(null);
  const [tab, setTab] = useState('matches');
  useEffect(() => {
    if (tab === 'matches') api('/api/matches').then((m) => setRes(m));
    else if (tab === 'likes') api('/api/swipes/likes').then(setRes);
    else api('/api/recipes' + qs({ q, per_page: 30 })).then((r) => setRes(r.items));
  }, [tab, q]);
  async function put(recipe_id, label) {
    try { await api('/api/plan/entries', { method: 'PUT', body: { week_start: week, day, slot, recipe_id, label } }); onClose(true); }
    catch (e) { toast(e.message); }
  }
  return html`<div class="sheet" onClick=${() => onClose(false)}><div class="panel" onClick=${(e) => e.stopPropagation()}>
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">${DAYS[day]} ${slot}</h2><button class="btn icon" onClick=${() => onClose(false)}>✕</button></div>
    <div class="row" style="margin:8px 0"><button class="btn sm" onClick=${() => put(null, 'Leftovers')}>🥡 Leftovers</button><button class="btn sm" onClick=${() => put(null, 'Eat out')}>🍽️ Eat out</button><button class="btn sm" onClick=${() => { const l = prompt('Label'); if (l) put(null, l); }}>✏️ Other</button></div>
    <div class="seg" style="margin-bottom:8px"><button class=${tab === 'matches' ? 'on' : ''} onClick=${() => setTab('matches')}>💚 Matches</button><button class=${tab === 'likes' ? 'on' : ''} onClick=${() => setTab('likes')}>My likes</button><button class=${tab === 'search' ? 'on' : ''} onClick=${() => setTab('search')}>Search</button></div>
    ${tab === 'search' && html`<input type="search" placeholder="Search library…" value=${q} onInput=${(e) => setQ(e.target.value)} style="margin-bottom:8px" />`}
    ${!res ? html`<${Spinner} />` : res.length === 0 ? html`<${Empty}>Nothing here yet.<//>` : res.map((r) => html`<button class="entry pick" key=${r.id} onClick=${() => put(r.id)}>
      <div class="thumb" style=${{ backgroundImage: r.thumb ? `url(${r.thumb})` : '' }}></div><div class="t">${r.title}<div class="muted small">${minutes(r.total_min)}</div></div><span class="btn sm">Add</span></button>`)}
  </div></div>`;
}

export function Plan({ week: weekArg }) {
  const { me } = useApp();
  const [week, setWeek] = useState(weekArg || mondayOf(todayISO()));
  const [plan, setPlan] = useState(null);
  const [adding, setAdding] = useState(null); // {day, slot}
  const [slots, setSlots] = useState(slotsEnabled());
  useEffect(() => { loadSlots().then(setSlots).catch(() => {}); }, []);
  const load = () => api('/api/plan' + qs({ week })).then(setPlan);
  useEffect(() => { setPlan(null); load(); }, [week]);
  useRefresh(useCallback(load, [week]));
  useEvents({ plan_changed: (d) => { if (d.slots) setSlots(d.slots); if (d.week_start === week) load(); } });
  async function remove(e) {
    try { await api('/api/plan/entries/' + e.id, { method: 'DELETE' }); } catch (err) { toast(err.message); load(); return; }
    load();
    toast(`Removed ${e.title || e.label}`, '', { label: 'Undo', fn: async () => {
      try {
        const back = await api('/api/plan/entries', { method: 'PUT', body: { week_start: week, day: e.day, slot: e.slot, recipe_id: e.recipe_id, label: e.label, servings: e.servings } });
        if (e.held && back?.id) await api('/api/plan/entries/' + back.id, { method: 'PATCH', body: { held: true } });
      } catch (err) { toast(err.message); }
      load();
    } });
  }
  async function servings(e, delta) { try { await api('/api/plan/entries/' + e.id, { method: 'PATCH', body: { servings: Math.max(1, (e.servings || 1) + delta) } }); } catch (err) { toast(err.message); } load(); }
  async function toggleHold(e) {
    try {
      await api('/api/plan/entries/' + e.id, { method: 'PATCH', body: { held: !e.held } });
      toast(e.held ? `${e.title} back on the grocery list — regenerate to add it` : `${e.title} held off the grocery list`);
    } catch (err) { toast(err.message); }
    load();
  }
  const today = todayISO();
  const thisMonday = mondayOf(today);
  return html`<div class="screen">
    <div class="topbar"><button class="btn icon" onClick=${() => setWeek(addDays(week, -7))}>‹</button>
      <h1 style="text-align:center;font-size:18px">Week of ${fmtDate(week, { month: 'short', day: 'numeric' })}${week === thisMonday ? '' : html` <button class="btn sm" onClick=${() => setWeek(thisMonday)}>today</button>`}</h1>
      <button class="btn icon" onClick=${() => setWeek(addDays(week, 7))}>›</button>
      <button class="btn icon" title="Reload" onClick=${() => { setPlan(null); load(); }}>↻</button></div>
    ${!plan ? html`<${Spinner} />` : html`<div class="week">${plan.days.map((d) => html`<div class=${'day ' + (d.date === today ? 'today' : '')} key=${d.date}>
      <h3><span>${DAYS[d.day]} <span class="muted small">${fmtDate(d.date, { month: 'short', day: 'numeric' })}</span></span></h3>
      ${slots.map((slot) => html`<div>
        ${slots.length > 1 && html`<div class="muted small" style="text-transform:capitalize">${slot}</div>`}
        ${d.entries.filter((e) => e.slot === slot).map((e) => html`<div class=${'entry ' + (e.held ? 'held' : '')} key=${e.id}>
          <a class="thumb" href=${e.recipe_id ? '#/recipe/' + e.recipe_id : null} style=${{ backgroundImage: e.thumb ? `url(${e.thumb})` : '' }}>${!e.thumb && (e.recipe_id ? '🍽️' : '🥡')}</a>
          <div class="t">${e.recipe_id ? html`<a href=${'#/recipe/' + e.recipe_id} style="color:inherit;text-decoration:none">${e.title}</a>` : e.label}
            ${e.recipe_id && html`<div class="muted small row" style="gap:4px">${minutes(e.total_min)}${e.servings ? html` · <button class="btn sm icon" aria-label="Fewer servings" onClick=${() => servings(e, -1)}>−</button> ${e.servings} servings <button class="btn sm icon" aria-label="More servings" onClick=${() => servings(e, 1)}>+</button>` : ''}</div>`}</div>
          ${e.recipe_id && html`<button class=${'cart ' + (e.held ? 'off' : 'on')} title=${e.held ? 'Held: not on the grocery list. Tap to shop for it.' : 'On the grocery list. Tap to hold it back.'} onClick=${() => toggleHold(e)}>
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="21" r="1"/><circle cx="20" cy="21" r="1"/><path d="M1 1h4l2.7 13.4a2 2 0 0 0 2 1.6h9.7a2 2 0 0 0 2-1.6L23 6H6"/>${e.held ? html`<line x1="3" y1="3" x2="21" y2="21" class="slash"/>` : null}</svg>
            <span>${e.held ? 'held' : ''}</span></button>`}
          <button class="btn sm icon" aria-label="Remove from plan" onClick=${() => remove(e)}>✕</button></div>`)}
        <button class="btn sm" style="margin:4px 0" onClick=${() => setAdding({ day: d.day, slot })}>＋ add</button>
      </div>`)}
    </div>`)}</div>
    <div class="row" style="margin-top:14px;justify-content:center"><a class="btn primary" href=${'#/grocery/' + week}>🛒 Grocery list for this week</a></div>`}
    ${adding && html`<${AddSheet} week=${week} day=${adding.day} slot=${adding.slot} onClose=${(changed) => { setAdding(null); if (changed) load(); }} />`}
  </div>`;
}
