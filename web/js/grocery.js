import { html, useCallback, useEffect, useRef, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api, qs } from '/js/api.js?v=__V__';
import { Empty, Spinner, toast, todayISO, mondayOf, addDays, fmtDate, useRefresh } from '/js/util.js?v=__V__';
import { useApp } from '/js/app.js?v=__V__';
import { useEvents } from '/js/deck.js?v=__V__';

const QUEUE_KEY = 'forkr.grocery.queue.v1';
const LAST_KEY = 'forkr.grocery.last.v1';

// Offline-tolerant checkbox writes: queue in localStorage, flush when back online.
function loadQueue() { try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || '[]'); } catch { return []; } }
function saveQueue(q) { localStorage.setItem(QUEUE_KEY, JSON.stringify(q)); }
let flushing = null;
// Drop an op only when the server says the request itself is bad (4xx other than auth/timeout/rate-limit).
// Network errors, 5xx, and 401/403/408/429 keep the op queued so a flaky tunnel or expired login never
// loses a checkbox. Single-flight: overlapping calls share one run and always re-read the queue.
export function flushQueue() {
  if (flushing) return flushing;
  flushing = (async () => {
    for (;;) {
      const q = loadQueue();
      if (!q.length) return true;
      const op = q[0];
      try { await api(`/api/grocery/items/${op.id}`, { method: 'PATCH', body: { checked: op.checked } }); }
      catch (e) {
        const s = e.status || 0;
        const retry = s === 0 || s >= 500 || [401, 403, 408, 429].includes(s);
        if (retry) return false;
      }
      const cur = loadQueue();
      const idx = cur.findIndex((o) => o.id === op.id && o.checked === op.checked);
      if (idx >= 0) cur.splice(idx, 1);
      saveQueue(cur);
    }
  })().finally(() => { flushing = null; });
  return flushing;
}
addEventListener('online', () => flushQueue());

export function Grocery({ week: weekArg }) {
  const { me } = useApp();
  const [week, setWeek] = useState(weekArg || mondayOf(todayISO()));
  const [data, setData] = useState(null);
  const [offline, setOffline] = useState(!navigator.onLine);
  const [showChecked, setShowChecked] = useState(false);
  const [manual, setManual] = useState('');
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [nextWeek, setNextWeek] = useState(0); // dishes planned next week, shown when this week's window is empty

  const autoRegen = useRef(null);
  async function load() {
    try {
      let d = await api('/api/grocery' + qs({ week }));
      // A day in the list has passed: regenerate so cooked dishes (and their share of merged amounts) drop off.
      if (d.stale && navigator.onLine && autoRegen.current !== d.generated_at) {
        autoRegen.current = d.generated_at;
        try { d = await api('/api/grocery/generate' + qs({ week }), { method: 'POST' }); toast('Updated for today: earlier days dropped off'); } catch {}
      }
      setData(d); setOffline(false);
      localStorage.setItem(LAST_KEY, JSON.stringify(d));
      if (!d.dishes?.length && week === mondayOf(todayISO())) {
        api('/api/plan' + qs({ week: addDays(week, 7) })).then((p) => setNextWeek(p.days.reduce((n, day) => n + day.entries.filter((e) => e.recipe_id).length, 0))).catch(() => {});
      } else setNextWeek(0);
    } catch (e) {
      const last = JSON.parse(localStorage.getItem(LAST_KEY) || 'null');
      if (last && last.week_start === week) { setData(last); setOffline(true); } else { toast('Offline and no saved list'); setData({ week_start: week, items: [], sections: [] }); setOffline(true); }
    }
  }
  useEffect(() => { setData(null); flushQueue().finally(load); }, [week]);
  useRefresh(useCallback(() => { flushQueue().finally(load); }, [week]));
  useEvents({ grocery_changed: (d) => { if (!d.week_start || d.week_start === week) load(); },
    grocery_item: (d) => { if (d.by_user_id !== me.id) setData((cur) => cur && { ...cur, items: cur.items.map((i) => (i.id === d.item.id ? d.item : i)) }); } });
  useEffect(() => { const on = () => setOffline(false), off = () => setOffline(true); addEventListener('online', on); addEventListener('offline', off); return () => { removeEventListener('online', on); removeEventListener('offline', off); }; }, []);

  async function generate(span) {
    setBusy(true);
    try {
      const d = await api('/api/grocery/generate' + qs({ week, span }), { method: 'POST' });
      setData(d); localStorage.setItem(LAST_KEY, JSON.stringify(d)); toast('List generated');
    } catch (e) { toast(e.message); } finally { setBusy(false); }
  }
  function toggle(it) {
    const checked = !it.checked;
    const next = { ...data, items: data.items.map((i) => (i.id === it.id ? { ...i, checked: checked ? 1 : 0 } : i)) };
    setData(next); localStorage.setItem(LAST_KEY, JSON.stringify(next));
    const q = loadQueue().filter((op) => op.id !== it.id); q.push({ id: it.id, checked }); saveQueue(q);
    flushQueue();
  }
  async function addManual(e) {
    e.preventDefault();
    if (!manual.trim()) return;
    try { await api('/api/grocery/items', { method: 'POST', body: { week, item: manual.trim() } }); setManual(''); load(); } catch (err) { toast(err.message); }
  }
  async function remove(it, quiet) {
    try { await api('/api/grocery/items/' + it.id, { method: 'DELETE' }); } catch (e) { toast(e.message); return; }
    setOpen(null); load();
    if (quiet) return;
    if (it.manual) toast(`Removed ${it.item}`, '', { label: 'Undo', fn: () => api('/api/grocery/items', { method: 'POST', body: { week, item: it.item } }).then(load).catch((e) => toast(e.message)) });
    else toast(`Removed ${it.item} (regenerate brings it back)`);
  }
  async function setSection(it, section) { try { await api('/api/grocery/items/' + it.id, { method: 'PATCH', body: { section } }); } catch (e) { toast(e.message); } setOpen(null); load(); }
  async function share() {
    const text = await (await fetch('/api/grocery/export' + qs({ week }))).text();
    if (navigator.share) { try { await navigator.share({ title: 'Groceries', text }); return; } catch {} }
    try { await navigator.clipboard.writeText(text); toast('Copied to clipboard'); } catch { prompt('Copy your list', text); }
  }
  async function clearChecked() {
    const items = data.items.filter((i) => i.checked && i.manual);
    try { for (const it of items) await api('/api/grocery/items/' + it.id, { method: 'DELETE' }); } catch (e) { toast(e.message); }
    load();
  }

  const thisMonday = mondayOf(todayISO());
  const sections = data ? [...new Set([...(data.sections || []), ...data.items.map((i) => i.section)])] : [];
  const visible = data ? data.items.filter((i) => showChecked || !i.checked) : [];
  const done = data ? data.items.filter((i) => i.checked).length : 0;
  return html`<div class="screen">
    <div class="topbar"><button class="btn icon" onClick=${() => setWeek(addDays(week, -7))}>‹</button>
      <h1 style="text-align:center;font-size:18px">Groceries · ${fmtDate(week, { month: 'short', day: 'numeric' })}${week === thisMonday ? '' : html` <button class="btn sm" onClick=${() => setWeek(thisMonday)}>today</button>`}</h1>
      <button class="btn icon" onClick=${() => setWeek(addDays(week, 7))}>›</button>
      <button class="btn icon" title="Reload" onClick=${() => { setData(null); flushQueue().finally(load); }}>↻</button></div>
    ${offline && html`<p class="small" style="color:var(--nope)">Offline — showing the saved list; checks will sync when you're back.</p>`}
    ${data && html`<div class="chips" style="padding-top:0">
      <span class="muted small" style="align-self:center;white-space:nowrap">Shop for</span>
      ${[[1, 'Today'], [2, '2 days'], [3, '3 days'], [0, 'Rest of week']].map(([n, l]) => html`<button class=${'chip ' + (data.shop_span === n ? 'on' : '')} disabled=${busy || offline} onClick=${() => generate(n)}>${l}</button>`)}</div>
    <p class="muted small" style="margin:0 0 8px">${data.from_day === data.to_day ? fmtDate(addDays(week, data.from_day), { weekday: 'short', month: 'short', day: 'numeric' }) : `${fmtDate(addDays(week, data.from_day), { weekday: 'short' })}–${fmtDate(addDays(week, data.to_day), { weekday: 'short', month: 'short', day: 'numeric' })}`}${data.dishes?.length ? ' · ' + data.dishes.map((d) => d.title).join(', ') : ' · nothing planned in this window'}${nextWeek ? html` · <a href=${'#/grocery/' + addDays(week, 7)} onClick=${() => setWeek(addDays(week, 7))}>${nextWeek} dish${nextWeek === 1 ? '' : 'es'} next week ›</a>` : ''}</p>`}
    <div class="row" style="margin-bottom:8px">
      <button class="btn primary sm" onClick=${() => generate()} disabled=${busy || offline}>${data?.generated_at ? '↻ Regenerate from plan' : '✨ Generate from plan'}</button>
      <button class="btn sm" onClick=${share}>⇪ Share / copy</button>
      <button class="btn sm" onClick=${() => setShowChecked(!showChecked)}>${showChecked ? 'Hide' : 'Show'} done (${done})</button>
      <a class="btn sm" href="#/settings">Pantry…</a></div>
    <form class="row" onSubmit=${addManual} style="margin-bottom:6px"><input type="text" placeholder="Add an item (e.g. paper towels)" value=${manual} onInput=${(e) => setManual(e.target.value)} class="grow" style="width:auto" /><button class="btn sm" type="submit">Add</button></form>
    ${data?.held?.length ? html`<div class="note"><b class="small">Held back (not on this list):</b> ${data.held.map((h, i) => html`${i ? ', ' : ' '}<span>${h.title} <span class="muted">(${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][h.day]})</span> <button class="btn sm" onClick=${async () => { try { await api('/api/plan/entries/' + h.id, { method: 'PATCH', body: { held: false } }); toast('Released — regenerate to add it'); } catch (e) { toast(e.message); } load(); }}>shop for it</button></span>`)}</div>` : null}
    ${!data ? html`<${Spinner} />` : data.items.length === 0 ? html`<${Empty}>${data.generated_at ? (data.dishes?.length ? 'Everything in the plan is a pantry staple. Add items by hand.' : 'Nothing planned in this window. Widen it above, or plan a meal.') : 'No list yet. Plan some meals, then generate.'}<//>`
      : sections.map((sec) => { const items = visible.filter((i) => i.section === sec); return items.length ? html`<div class="gsec" key=${sec}><h3>${sec}</h3>
        ${items.map((it) => html`<div class=${'gitem ' + (it.checked ? 'checked' : '')} key=${it.id}>
          <input type="checkbox" checked=${!!it.checked} onChange=${() => toggle(it)} />
          <div class="t" onClick=${() => setOpen(open === it.id ? null : it.id)}>
            <span>${it.item}</span>${it.display && html` <span class="muted">${it.display}</span>`}${it.manual ? html` <span class="tag">manual</span>` : ''}
            ${open === it.id && html`<div class="src">${it.sources.map((s) => html`<div>• ${s.raw_text} <em>(${s.title}${s.factor !== 1 ? ` ×${s.factor}` : ''})</em></div>`)}
              <div class="row" style="margin-top:6px"><select style="width:auto" value=${it.section} onChange=${(e) => setSection(it, e.target.value)}>${(data.sections || []).map((s) => html`<option value=${s}>${s}</option>`)}</select>
                <button class="btn sm" onClick=${() => api('/api/grocery/pantry', { method: 'POST', body: { item: it.item } }).then(() => { toast(`"${it.item}" marked always-have`); remove(it, true); }).catch((e) => toast(e.message))}>Always have</button>
                <button class="btn sm danger" onClick=${() => remove(it)}>Remove</button></div></div>`}
          </div></div>`)}</div>` : null; })}
    ${data && done > 0 && html`<p class="muted small" style="text-align:center;margin-top:16px">${done} of ${data.items.length} done</p>`}
  </div>`;
}
