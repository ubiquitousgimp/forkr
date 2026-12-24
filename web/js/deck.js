import { html, useCallback, useEffect, useRef, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api, qs } from '/js/api.js?v=__V__';
import { Empty, Spinner, minutes, stars, toast, vibrate, nav, useRefresh, refreshNow } from '/js/util.js?v=__V__';
import { useApp } from '/js/app.js?v=__V__';
import { Filters, RecipeCard } from '/js/library.js?v=__V__';
import { PlanSheet } from '/js/plan.js?v=__V__';

const FILTER_KEY = 'forkr.deck.filters.v1';
const THRESH = 90;   // px of horizontal drag to commit a swipe
const UP_THRESH = 110;

// Live match/like notifications shared by every screen: one EventSource, a registry of handlers,
// rebuilt when the phone comes back from the background with the stream closed.
const listeners = new Map();
let es = null;
function connectEvents() {
  try { es?.close(); } catch {}
  try { es = new EventSource('/api/events'); } catch { es = null; return; }
  for (const [ev, fns] of listeners) es.addEventListener(ev, (e) => { const d = JSON.parse(e.data); fns.forEach((fn) => fn(d)); });
}
function ensureEvents() {
  if (!es || es.readyState === 2) { connectEvents(); refreshNow(); }
}
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') ensureEvents(); });
export function useEvents(handlers) {
  // Handlers are read through a ref so they always see the latest closure (current week, me, etc.)
  // while the registration itself happens once.
  const ref = useRef(handlers); ref.current = handlers;
  useEffect(() => {
    let needConnect = false;
    const bound = {};
    for (const ev of Object.keys(handlers)) {
      bound[ev] = (d) => ref.current[ev]?.(d);
      if (!listeners.has(ev)) { listeners.set(ev, new Set()); needConnect = true; }
      listeners.get(ev).add(bound[ev]);
    }
    if (!es || needConnect) connectEvents();
    return () => { for (const [ev, fn] of Object.entries(bound)) listeners.get(ev)?.delete(fn); };
  }, []);
}

function SwipeCard({ r, top, onSwipe, onOpen, flipped, setFlipped }) {
  const el = useRef();
  const drag = useRef(null);
  const [pos, setPos] = useState({ x: 0, y: 0 });
  const [anim, setAnim] = useState(false);

  function down(e) {
    if (!top || e.button > 0) return;
    drag.current = { sx: e.clientX, sy: e.clientY, moved: false, t: Date.now() };
    el.current.setPointerCapture(e.pointerId);
    setAnim(false);
  }
  function move(e) {
    if (!drag.current) return;
    const dx = e.clientX - drag.current.sx, dy = e.clientY - drag.current.sy;
    if (Math.abs(dx) > 6 || Math.abs(dy) > 6) drag.current.moved = true;
    setPos({ x: dx, y: dy });
  }
  function up(e) {
    if (!drag.current) return;
    const d = drag.current; drag.current = null;
    const { x, y } = pos;
    if (!d.moved) { setPos({ x: 0, y: 0 }); if (Date.now() - d.t < 400) setFlipped(!flipped); return; }
    if (y < -UP_THRESH && Math.abs(x) < THRESH) return fly('super');
    if (x > THRESH) return fly('like');
    if (x < -THRESH) return fly('pass');
    setAnim(true); setPos({ x: 0, y: 0 });
  }
  function fly(dir) {
    setAnim(true);
    setPos(dir === 'like' ? { x: innerWidth, y: pos.y } : dir === 'pass' ? { x: -innerWidth, y: pos.y } : { x: 0, y: -innerHeight });
    vibrate(dir === 'super' ? [20, 30, 20] : 15);
    setTimeout(() => onSwipe(dir), 220);
  }
  useEffect(() => { if (top && r._fly) fly(r._fly); }, [r._fly]);

  const rot = pos.x / 18;
  const style = { transform: `translate(${pos.x}px, ${pos.y}px) rotate(${rot}deg) scale(${top ? 1 : 0.96})`, transition: anim ? 'transform .22s ease-out' : 'none', zIndex: top ? 2 : 1 };
  const likeOp = Math.min(1, Math.max(0, pos.x / THRESH)), nopeOp = Math.min(1, Math.max(0, -pos.x / THRESH)), superOp = Math.min(1, Math.max(0, -pos.y / UP_THRESH));
  return html`<div class="swipe-card" ref=${el} style=${style} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}>
    ${r.image ? html`<div class="img" style=${{ backgroundImage: `url(${r.image})` }}>${r.partner_liked && html`<span class="partner">${r.partner_super ? '⭐ ' : '❤️ '}they like this</span>`}${r.fans && html`<span class="fans">👍 ${r.fans}</span>`}</div>` : html`<div class="img ph">🍽️${r.partner_liked && html`<span class="partner">❤️ they like this</span>`}${r.fans && html`<span class="fans">👍 ${r.fans}</span>`}</div>`}
    <div class="info"><h2>${r.title}</h2><div class="row muted small"><span class="star">${stars(r.rating)}</span><span>${minutes(r.total_min)}</span><span>${(r.tags || []).slice(0, 3).join(' · ')}</span></div></div>
    <div class="stamp like" style=${{ opacity: likeOp }}>Like</div>
    <div class="stamp nope" style=${{ opacity: nopeOp }}>Nope</div>
    <div class="stamp super" style=${{ opacity: superOp }}>Cook it!</div>
    ${flipped && top && html`<div class="back"><h2>${r.title}</h2><p class="muted small">${r.author || ''}${r.yield_text ? ' · ' + r.yield_text : ''}</p>
      ${r.description && html`<p>${r.description}</p>`}
      <ul class="ings small">${(r.ingredients || []).map((i) => html`<li>${i.raw_text}</li>`)}</ul>
      <div class="row" style="margin-top:10px"><button class="btn sm" onClick=${(e) => { e.stopPropagation(); onOpen(); }}>Full recipe ›</button></div></div>`}
  </div>`;
}

export function Deck() {
  const { me, partner } = useApp();
  const saved = (() => { try { return JSON.parse(localStorage.getItem(FILTER_KEY)) || {}; } catch { return {}; } })();
  const [f, setF] = useState({ tags: [], max_min: 0, min_rating: 0, order: 'smart', only_partner: false, ...saved });
  const [cards, setCards] = useState(null);
  const [meta, setMeta] = useState({ remaining: 0, pending: 0 });
  const [flipped, setFlipped] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [planFor, setPlanFor] = useState(null);
  const loading = useRef(false);
  const seq = useRef(0);          // a reset (filter change) supersedes any fetch still in flight
  const committed = useRef(new Set());
  const details = useRef({});

  const params = () => ({ tags: f.tags, max_min: f.max_min || undefined, min_rating: f.min_rating || undefined, order: f.order, only_partner: f.only_partner || undefined });
  async function load(reset) {
    if (loading.current && !reset) return;
    const mine = ++seq.current; loading.current = true;
    try {
      const res = await api('/api/deck' + qs({ ...params(), limit: 10 }));
      if (mine !== seq.current) return;  // filters changed meanwhile: these cards belong to the old filters
      setMeta({ remaining: res.remaining, pending: res.pending });
      setCards((cur) => {
        const have = new Set(reset ? [] : (cur || []).map((c) => c.id));
        return [...(reset ? [] : cur || []), ...res.items.filter((c) => !have.has(c.id) && !committed.current.has(c.id))];
      });
    } catch (e) { if (mine === seq.current) { toast(e.message); setCards((cur) => cur || []); } }
    finally { if (mine === seq.current) loading.current = false; }
  }
  useEffect(() => { localStorage.setItem(FILTER_KEY, JSON.stringify(f)); setCards(null); load(true); }, [f.tags.join(','), f.max_min, f.min_rating, f.order, f.only_partner]);
  useEffect(() => { if (cards && cards.length <= 3 && cards.length < meta.remaining) load(false); }, [cards?.length]);
  // Prefetch ingredients for the top card so the flip is instant.
  useEffect(() => {
    const top = cards?.[0];
    if (top && !top.ingredients && !details.current[top.id]) {
      details.current[top.id] = true;
      api('/api/recipes/' + top.id).then((d) => setCards((cur) => cur && cur.map((c) => (c.id === top.id ? { ...c, ingredients: d.ingredients, description: d.description } : c)))).catch(() => { details.current[top.id] = false; });
    }
  }, [cards?.[0]?.id]);
  // Coming back to the foreground tops the deck up quietly instead of wiping it to a spinner and reshuffling.
  useRefresh(useCallback(() => { load(false); }, [f]));
  useEvents({
    match: (d) => { if (d.by_user_id !== me.id) { toast(`💚 It's a match: ${d.title}`, 'match'); vibrate([30, 50, 30]); } },
    like: (d) => { if (d.by_user_id !== me.id) setMeta((m) => ({ ...m, pending: m.pending + 1 })); },
  });
  useEffect(() => {
    const onKey = (e) => { if (!cards?.length) return; if (e.key === 'ArrowRight') act('like'); else if (e.key === 'ArrowLeft') act('pass'); else if (e.key === 'ArrowUp') act('super'); else if (e.key === 'Backspace') undo(); };
    addEventListener('keydown', onKey); return () => removeEventListener('keydown', onKey);
  }, [cards]);

  async function commit(dir) {
    const top = cards[0];
    if (!top || committed.current.has(top.id)) return;
    committed.current.add(top.id);
    setFlipped(false);
    setCards((cur) => cur.slice(1));
    setMeta((m) => ({ ...m, remaining: Math.max(0, m.remaining - 1), pending: top.partner_liked ? Math.max(0, m.pending - 1) : m.pending }));
    try {
      const res = await api('/api/swipes', { method: 'POST', body: { recipe_id: top.id, direction: dir } });
      // A match is a toast, not an interruption: planning happens on the Matches tab (tap the toast to go there).
      if (res.new_match) { toast(`💚 It's a match: ${top.title}`, 'match'); vibrate([30, 50, 30]); }
    } catch (e) { toast('Swipe failed: ' + e.message); }
  }
  function act(dir) { if (!cards?.length) return; setCards((cur) => [{ ...cur[0], _fly: dir }, ...cur.slice(1)]); }
  async function undo() {
    try {
      const res = await api('/api/swipes/last', { method: 'DELETE' });
      if (res.recipe) { committed.current.delete(res.recipe.id); setCards((cur) => [res.recipe, ...(cur || [])]); setMeta((m) => ({ ...m, remaining: m.remaining + 1 })); toast('Undone'); }
    } catch (e) { toast(e.status === 404 ? 'Nothing to undo' : e.message); }
  }

  return html`<div class="screen">
    <div class="topbar"><h1>Swipe</h1>
      ${meta.pending > 0 && html`<button class=${'chip ' + (f.only_partner ? 'on' : '')} onClick=${() => setF({ ...f, only_partner: !f.only_partner })}>❤️ ${meta.pending} from ${partner?.name || 'them'}</button>`}
      <button class="btn icon" onClick=${() => setShowFilters(!showFilters)} title="Filters">${showFilters ? '✕' : '⚙︎'}</button>
      <a class="btn icon" href="#/settings" title="Settings"><span class="avatar" style=${{ borderColor: me.color }}>${me.emoji}</span></a></div>
    ${showFilters && html`<div style="margin-bottom:8px"><${Filters} f=${f} setF=${setF} />
      <div class="chips"><button class=${'chip ' + (f.order === 'smart' ? 'on' : '')} onClick=${() => setF({ ...f, order: 'smart' })}>Shuffle</button><button class=${'chip ' + (f.order === 'newest' ? 'on' : '')} onClick=${() => setF({ ...f, order: 'newest' })}>Newest first</button>
        ${(f.tags.length || f.max_min || f.min_rating) ? html`<button class="chip" onClick=${() => setF({ ...f, tags: [], max_min: 0, min_rating: 0 })}>Clear</button>` : null}</div></div>`}
    ${cards === null ? html`<${Spinner} />` : cards.length === 0
      ? html`<${Empty}>${meta.remaining === 0 ? "You've swiped everything. Passes come back after 90 days, or add new recipes." : 'Nothing left with these filters.'}<//>`
      : html`<div class="deck-wrap">${cards.slice(0, 3).reverse().map((c, i, arr) => html`<${SwipeCard} key=${c.id} r=${c} top=${i === arr.length - 1} flipped=${flipped} setFlipped=${setFlipped} onOpen=${() => nav('#/recipe/' + c.id)} onSwipe=${commit} />`)}</div>
        <div class="deck-actions">
          <button class="undo" onClick=${undo} title="Undo">↶</button>
          <button class="nope" onClick=${() => act('pass')} title="Pass">✕</button>
          <button class="super" onClick=${() => act('super')} title="I'll cook this">⭐</button>
          <button class="like" onClick=${() => act('like')} title="Like">♥</button>
        </div>
        <p class="muted small" style="text-align:center">${meta.remaining} left · tap card for ingredients</p>`}
    ${planFor && html`<${PlanSheet} recipe=${planFor} onClose=${() => setPlanFor(null)} />`}
  </div>`;
}

export function Matches() {
  const { me, partner } = useApp();
  const [tab, setTab] = useState('matches');
  const [data, setData] = useState({});
  const [planFor, setPlanFor] = useState(null);
  async function load() {
    const [matches, pending, likes] = await Promise.all([api('/api/matches'), api('/api/matches/pending'), api('/api/swipes/likes')]);
    setData({ matches, pending, likes });
  }
  useEffect(() => { load(); }, []);
  useRefresh(useCallback(load, []));
  useEvents({ match: () => load(), like: () => load() });
  const list = data[tab];
  return html`<div class="screen wide">
    <div class="topbar"><h1>Matches</h1></div>
    <div class="seg" style="margin-bottom:10px">
      <button class=${tab === 'matches' ? 'on' : ''} onClick=${() => setTab('matches')}>💚 Both (${data.matches?.length ?? '…'})</button>
      <button class=${tab === 'pending' ? 'on' : ''} onClick=${() => setTab('pending')}>${partner?.name || 'Their'} likes (${data.pending?.length ?? '…'})</button>
      <button class=${tab === 'likes' ? 'on' : ''} onClick=${() => setTab('likes')}>My likes (${data.likes?.length ?? '…'})</button></div>
    ${!list ? html`<${Spinner} />` : list.length === 0 ? html`<${Empty}>${tab === 'matches' ? 'No matches yet. Keep swiping!' : tab === 'pending' ? `Nothing ${partner?.name || 'they'} liked that you haven't seen.` : "You haven't liked anything yet."}<//>`
      : html`<div class="grid">${list.map((r) => html`<div key=${r.id} style="position:relative"><${RecipeCard} r=${r} extra=${r.supers ? html`<span>⭐${r.supers}</span>` : null} />
          <button class="btn sm primary" style="position:absolute;top:8px;right:8px" onClick=${() => setPlanFor(r)}>📅</button></div>`)}</div>`}
    ${tab === 'pending' && list?.length ? html`<p style="text-align:center;margin-top:14px"><a class="btn primary" href="#/deck" onClick=${() => localStorage.setItem(FILTER_KEY, JSON.stringify({ ...(JSON.parse(localStorage.getItem(FILTER_KEY) || '{}')), only_partner: true }))}>Swipe these first ›</a></p>` : null}
    ${planFor && html`<${PlanSheet} recipe=${planFor} onClose=${() => setPlanFor(null)} />`}
  </div>`;
}
