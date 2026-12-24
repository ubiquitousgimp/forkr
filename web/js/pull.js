import { html, useEffect, useRef, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api, qs } from '/js/api.js?v=__V__';
import { Empty, Spinner, minutes, stars, toast, useDebounced } from '/js/util.js?v=__V__';
import { useApp } from '/js/app.js?v=__V__';

// Browse the linked household's library and copy recipes (photo included) into this one.
export function Pull() {
  const { upstream } = useApp();
  const [q, setQ] = useState('');
  const dq = useDebounced(q, 300);
  const [res, setRes] = useState(null);     // {total, items}
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState({});     // upstream id -> true while copying
  const [bulk, setBulk] = useState(null);   // {done, total, added}
  const stop = useRef(false);
  const seq = useRef(0);

  async function load(p) {
    const mine = ++seq.current; setLoading(true); setErr(null);
    try {
      const r = await api('/api/upstream/recipes' + qs({ q: dq, page: p, per_page: 40 }));
      if (mine !== seq.current) return;
      setRes((cur) => (p === 1 ? r : { ...r, items: [...(cur?.items || []), ...r.items] })); setPage(p);
    } catch (e) { if (mine === seq.current) setErr(e.message); }
    finally { if (mine === seq.current) setLoading(false); }
  }
  useEffect(() => { setRes(null); load(1); }, [dq]);

  const mark = (id, local_id) => setRes((cur) => cur && { ...cur, items: cur.items.map((i) => (i.id === id ? { ...i, local_id } : i)) });
  async function add(r) {
    setBusy((b) => ({ ...b, [r.id]: true }));
    try {
      const out = await api(`/api/upstream/recipes/${r.id}/import`, { method: 'POST', timeout: 60000 });
      mark(r.id, out.recipe_id);
      toast(out.created ? `Added ${r.title}` : `${r.title} was already in your library`);
      if (out.warning) toast(out.warning);
    } catch (e) { toast(e.message); }
    finally { setBusy((b) => { const n = { ...b }; delete n[r.id]; return n; }); }
  }
  // "Add all": walk every page of the current search on the server side list, one recipe at a time, stoppable.
  async function addAll() {
    if (!res || !confirm(`Copy all ${res.total} ${dq ? 'matching ' : ''}recipes into your library? You can stop it at any time.`)) return;
    stop.current = false;
    let done = 0, added = 0;
    setBulk({ done, total: res.total, added });
    try {
      for (let p = 1; !stop.current; p++) {
        const pg = await api('/api/upstream/recipes' + qs({ q: dq, page: p, per_page: 50 }));
        if (!pg.items.length) break;
        for (const r of pg.items) {
          if (stop.current) break;
          if (!r.local_id) {
            try { const out = await api(`/api/upstream/recipes/${r.id}/import`, { method: 'POST', timeout: 60000 }); if (out.created) added++; mark(r.id, out.recipe_id); }
            catch (e) { toast(`${r.title}: ${e.message}`); if (e.status === 0 || e.status === 503) { stop.current = true; break; } }
          }
          done++; setBulk({ done, total: pg.total, added });
        }
        if (p * 50 >= pg.total) break;
      }
    } catch (e) { toast(e.message); }
    setBulk(null);
    toast(`${added} recipe${added === 1 ? '' : 's'} added${stop.current ? ' (stopped)' : ''}`);
    load(1);
  }

  if (!upstream?.configured) return html`<div class="screen"><div class="topbar"><button class="btn icon" onClick=${() => history.back()}>‹</button><h1>Shared recipes</h1></div><${Empty}>This __APP__ isn't linked to another household.<//></div>`;
  const left = res ? res.items.filter((i) => !i.local_id).length : 0;
  return html`<div class="screen wide">
    <div class="topbar"><button class="btn icon" aria-label="Back" onClick=${() => history.back()}>‹</button><h1 style="font-size:18px">${upstream.name}'s recipes</h1></div>
    <p class="muted small" style="margin-top:0">Copy any of these into your own library. Your copy is yours: edit it, plan it, swipe on it. Nothing you do here changes theirs.</p>
    <div class="row" style="margin-bottom:8px"><input type="search" class="grow" style="width:auto" placeholder="Search their recipes…" value=${q} onInput=${(e) => setQ(e.target.value)} />
      ${bulk ? html`<button class="btn sm danger" onClick=${() => { stop.current = true; }}>Stop</button>`
        : html`<button class="btn sm" disabled=${!res || !res.total || loading} onClick=${addAll}>Add all ${res ? res.total : ''}</button>`}</div>
    ${bulk && html`<p class="small">Copying… ${bulk.done} of ${bulk.total} checked, ${bulk.added} added</p>`}
    ${err && html`<p class="small" style="color:var(--nope)">⚠︎ ${err} <button class="btn sm" onClick=${() => load(1)}>Retry</button></p>`}
    ${!res && !err ? html`<${Spinner} />` : res && res.total === 0 ? html`<${Empty}>Nothing matches.<//>` : res && html`
      <p class="muted small">${res.total} recipe${res.total === 1 ? '' : 's'}${left < res.items.length ? ` · ${res.items.length - left} of the ones shown are already yours` : ''}</p>
      <div class="pull-list">${res.items.map((r) => html`<div class="entry" key=${r.id}>
        <div class="thumb" style=${{ backgroundImage: r.has_image ? `url(/api/upstream/thumb/${r.id})` : '' }}>${!r.has_image && '🍽️'}</div>
        <div class="t">${r.title}<div class="muted small"><span class="star">${stars(r.rating)}</span> ${minutes(r.total_min)}${r.author ? ' · ' + r.author : ''}</div></div>
        ${r.local_id ? html`<a class="btn sm" href=${'#/recipe/' + r.local_id}>Added ✓</a>`
          : html`<button class="btn sm primary" disabled=${busy[r.id] || !!bulk} onClick=${() => add(r)}>${busy[r.id] ? '…' : 'Add'}</button>`}
      </div>`)}</div>
      ${res.items.length < res.total && html`<p style="text-align:center;margin-top:12px"><button class="btn" disabled=${loading} onClick=${() => load(page + 1)}>${loading ? 'Loading…' : 'Show more'}</button></p>`}`}
  </div>`;
}
