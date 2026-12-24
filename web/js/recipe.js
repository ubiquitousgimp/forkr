import { html, useEffect, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api } from '/js/api.js?v=__V__';
import { Empty, Spinner, minutes, stars, scaledLine, toast, nav } from '/js/util.js?v=__V__';
import { useApp } from '/js/app.js?v=__V__';
import { CookMode } from '/js/cook.js?v=__V__';
import { tagLabel } from '/js/library.js?v=__V__';
import { PlanSheet } from '/js/plan.js?v=__V__';

function Servings({ base, value, onChange }) {
  return html`<div class="row"><span class="muted small">Servings</span>
    <div class="stepper"><button onClick=${() => onChange(Math.max(1, value - 1))}>−</button><span>${value}</span><button onClick=${() => onChange(value + 1)}>+</button></div>
    ${value !== base && html`<button class="btn sm" onClick=${() => onChange(base)}>reset</button>`}</div>`;
}

export function Recipe({ id, cook }) {
  const { me } = useApp();
  const [r, setR] = useState(null);
  const [err, setErr] = useState(null);
  const [servings, setServings] = useState(null);
  const [note, setNote] = useState('');
  const [extra, setExtra] = useState('');
  const [planOpen, setPlanOpen] = useState(false);
  const [swipe, setSwipe] = useState(null);

  useEffect(() => {
    api('/api/recipes/' + id).then((d) => { setR(d); setServings(d.servings || 4); }).catch((e) => setErr(e.message));
    api('/api/swipes/mine/' + id).then(setSwipe).catch(() => {});
  }, [id]);

  if (err) return html`<div class="screen"><${Empty}>${err}<//></div>`;
  if (!r) return html`<div class="screen"><${Spinner} /></div>`;
  const base = r.servings || 4;
  const factor = servings / base;
  if (cook) return html`<${CookMode} r=${r} factor=${factor} servings=${servings} setServings=${setServings} onClose=${() => nav('#/recipe/' + id)} />`;

  async function addExtra(e) {
    e.preventDefault();
    if (!extra.trim()) return;
    try { const x = await api(`/api/recipes/${id}/extras`, { method: 'POST', body: { text: extra } }); setR({ ...r, extras: [...r.extras, x] }); setExtra(''); }
    catch (err) { toast(err.message); }
  }
  async function delExtra(x) {
    try { await api(`/api/recipes/${id}/extras/${x.id}`, { method: 'DELETE' }); } catch (err) { toast(err.message); return; }
    setR((cur) => ({ ...cur, extras: cur.extras.filter((y) => y.id !== x.id) }));
    toast(`Removed "${x.raw_text}"`, '', { label: 'Undo', fn: async () => {
      try { const back = await api(`/api/recipes/${id}/extras`, { method: 'POST', body: { text: x.raw_text } }); setR((cur) => ({ ...cur, extras: [...cur.extras, back] })); }
      catch (err) { toast(err.message); }
    } });
  }
  async function addNote() {
    if (!note.trim()) return;
    try { const n = await api(`/api/recipes/${id}/notes`, { method: 'POST', body: { body: note } }); setR({ ...r, notes: [...r.notes, n] }); setNote(''); }
    catch (err) { toast(err.message); }
  }
  async function delNote(n) {
    if (!confirm(`Delete ${n.user_name ? n.user_name + "'s" : 'this'} note?`)) return;
    try { await api(`/api/recipes/${id}/notes/${n.id}`, { method: 'DELETE' }); setR((cur) => ({ ...cur, notes: cur.notes.filter((m) => m.id !== n.id) })); }
    catch (err) { toast(err.message); }
  }
  async function doSwipe(direction) {
    try {
      const res = await api('/api/swipes', { method: 'POST', body: { recipe_id: id, direction } });
      setSwipe({ direction });
      toast(res.matched ? "It's a match! 💚" : direction === 'pass' ? 'Passed' : 'Liked ❤️', res.matched ? 'match' : '');
    } catch (err) { toast(err.message); }
  }
  // Un-like forgets the swipe (not a pass): the recipe comes back to the deck and to the partner's "likes" list.
  async function unlike() {
    try {
      const res = await api('/api/swipes/' + id, { method: 'DELETE' });
      setSwipe(null);
      toast(res.match_ended ? 'Un-liked · no longer a match' : 'Un-liked', '', { label: 'Undo', fn: () => doSwipe('like') });
    } catch (err) { toast(err.message); }
  }
  async function archive() {
    if (!confirm(`Delete “${r.title}” for both of you?\n\nIt leaves the library, both your likes and any match. Planned meals keep its name. This can't be undone.`)) return;
    try { await api('/api/recipes/' + id, { method: 'DELETE' }); toast('Deleted'); nav('#/library'); }
    catch (err) { toast(err.message); }
  }

  return html`<div class="screen">
    <div class="topbar"><button class="btn icon" onClick=${() => history.back()}>‹</button><div class="grow"></div>
      <a class="btn icon" href=${'#/add/' + id} title="Edit">✎</a></div>
    <div class="hero">${r.image ? html`<img src=${r.image} alt="" />` : html`<div class="card"><div class="img ph" style="aspect-ratio:16/9">🍽️</div></div>`}</div>
    <h1>${r.title}</h1>
    <p class="muted">${[r.author, r.source_site && (/^https?:\/\//i.test(r.source_url || '') ? html`<a href=${r.source_url} target="_blank" rel="noopener noreferrer">${r.source_site}</a>` : r.source_site)].filter(Boolean).map((x, i) => html`${i ? ' · ' : ''}${x}`)}</p>
    <div class="row" style="margin:6px 0 10px">
      ${r.rating != null && html`<span class="star">${stars(r.rating)}</span><span class="muted small">(${r.rating_count})</span>`}
      ${r.total_min != null && html`<span>⏱ ${minutes(r.total_min)}</span>`}
      ${r.yield_text && html`<span class="muted">${r.yield_text}</span>`}
      ${r.needs_review ? html`<span class="tag" style="color:var(--nope)">needs review</span>` : null}
      ${r.fans?.length ? html`<span class="tag">👍 ${r.fans.join(', ')}</span>` : null}
    </div>
    <div class="row" style="margin-bottom:8px">
      <a class="btn primary" href=${'#/cook/' + id}>🍳 Cook</a>
      <button class="btn" onClick=${() => setPlanOpen(true)}>📅 Plan it</button>
      <a class="btn" href=${'/api/recipes/' + id + '/pdf' + (servings !== base ? '?servings=' + servings : '')} target="_blank" rel="noopener" title="Printable PDF">🖨 PDF</a>
      ${swipe?.direction === 'like' || swipe?.direction === 'super' ? html`<button class="btn" style="color:var(--like)" title="Tap to un-like" onClick=${unlike}>❤️ Liked</button>`
        : swipe?.direction === 'pass' ? html`<button class="btn" title="You passed on this. Tap to like it." onClick=${() => doSwipe('like')}>♡ Like <span class="muted small">(passed)</span></button>`
        : html`<button class="btn" onClick=${() => doSwipe('like')}>♡ Like</button>`}
    </div>
    ${r.description && html`<p>${r.description}</p>`}
    <div class="tagrow">${r.tags.map((t) => html`<a class="tag" href="#/library" onClick=${() => localStorage.setItem('forkr.library.filters.v1', JSON.stringify({ tags: [t.name], max_min: 0, min_rating: 0, sort: 'rating' }))}>${tagLabel(t.name)}</a>`)}</div>

    <div class="section"><div class="row" style="justify-content:space-between"><h2>Ingredients</h2><${Servings} base=${base} value=${servings} onChange=${setServings} /></div>
      <ul class="ings">${r.ingredients.map((i) => html`<li key=${i.id}><span>${scaledLine(i, factor)}</span></li>`)}</ul>
      <div style="margin-top:12px"><b class="small">Also buy</b> <span class="muted small">— sides and extras the recipe doesn't list (rice, bread, wine…). Saved with the recipe and added to the grocery list when it's planned.</span>
        ${r.extras.length ? html`<ul class="ings extras">${r.extras.map((x) => html`<li key=${x.id}><span class="grow">${scaledLine(x, factor)}</span><button class="btn sm icon" aria-label="Remove" onClick=${() => delExtra(x)}>✕</button></li>`)}</ul>` : null}
        <form class="row" style="margin-top:6px" onSubmit=${addExtra}><input type="text" placeholder="e.g. 2 cups basmati rice" value=${extra} onInput=${(e) => setExtra(e.target.value)} class="grow" style="width:auto" /><button class="btn sm" type="submit" disabled=${!extra.trim()}>Add</button></form></div></div>

    <div class="section"><h2>Steps</h2>
      <ol class="steps">${r.instructions.map((s, i) => html`<li key=${i}><div>${s.heading && html`<span class="heading">${s.heading}</span>`}${s.text}</div></li>`)}</ol></div>

    <div class="section"><h2>Notes</h2>
      ${r.notes.map((n) => html`<div class="note" key=${n.id}><div class="row" style="justify-content:space-between"><b class="small">${n.user_name || '—'}</b><button class="btn sm icon" aria-label="Delete note" onClick=${() => delNote(n)}>✕</button></div>${n.body}</div>`)}
      <textarea placeholder="e.g. used half the sugar, great with rice" value=${note} onInput=${(e) => setNote(e.target.value)}></textarea>
      <div class="row" style="margin-top:6px"><button class="btn" onClick=${addNote} disabled=${!note.trim()}>Add note</button></div></div>

    ${r.nutrition && html`<details class="section"><summary>Nutrition (per serving)</summary>
      <table class="small" style="margin-top:8px">${Object.entries(r.nutrition).map(([k, v]) => html`<tr><td class="muted" style="padding-right:12px">${k.replace(/Content$/, '')}</td><td>${v}</td></tr>`)}</table></details>`}

    <div class="section row"><button class="btn danger sm" onClick=${archive}>Delete recipe</button></div>
    ${planOpen && html`<${PlanSheet} recipe=${r} onClose=${() => setPlanOpen(false)} />`}
  </div>`;
}

