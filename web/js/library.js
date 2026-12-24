import { html, useCallback, useEffect, useRef, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api, qs } from '/js/api.js?v=__V__';
import { Empty, Spinner, minutes, stars, toast, useDebounced, useRefresh } from '/js/util.js?v=__V__';
import { useApp } from '/js/app.js?v=__V__';

const FILTER_KEY = 'forkr.library.filters.v1';
const QUICK_TAGS = ['weeknight', 'easy', 'quick', 'vegetarian', 'one pot', 'seafood', 'poultry', 'pastas', 'dessert', 'breakfast', 'side dish', 'cocktails'];
const TIMES = [[0, 'Any time'], [30, '≤ 30 min'], [45, '≤ 45 min'], [60, '≤ 1 h']];

export function RecipeCard({ r, href, extra }) {
  return html`<a class="card" href=${href || '#/recipe/' + r.id}>
    ${r.thumb ? html`<div class="img"><img src=${r.thumb} alt="" loading="lazy" decoding="async" /></div>` : html`<div class="img ph">🍽️</div>`}
    <div class="body">
      <div class="title">${r.title}</div>
      <div class="meta"><span class="star">${stars(r.rating)}</span><span>${minutes(r.total_min)}</span>${extra}</div>
    </div></a>`;
}

export const TAG_LABEL = { 'non nyt': 'non NYT' };
export const tagLabel = (t) => TAG_LABEL[t] || t;

export function Filters({ f, setF, tags }) {
  const toggle = (t) => setF({ ...f, tags: f.tags.includes(t) ? f.tags.filter((x) => x !== t) : [...f.tags, t] });
  const shown = [...new Set([...f.tags, ...QUICK_TAGS.filter((t) => !tags || tags.has(t))])];
  return html`
    <div class="chips">
      ${TIMES.map(([m, l]) => html`<button class=${'chip ' + ((f.max_min || 0) === m ? 'on' : '')} onClick=${() => setF({ ...f, max_min: m })}>${l}</button>`)}
      <button class=${'chip ' + (f.min_rating ? 'on' : '')} onClick=${() => setF({ ...f, min_rating: f.min_rating ? 0 : 4.5 })}>★ 4.5+</button>
    </div>
    <div class="chips">${shown.map((t) => html`<button class=${'chip ' + (f.tags.includes(t) ? 'on' : '')} onClick=${() => toggle(t)}>${tagLabel(t)}</button>`)}</div>`;
}

export function Library() {
  const { me, upstream } = useApp();
  const saved = (() => { try { return JSON.parse(localStorage.getItem(FILTER_KEY)) || {}; } catch { return {}; } })();
  const [f, setF] = useState({ q: '', tags: [], max_min: 0, min_rating: 0, sort: 'rating', ...saved });
  const q = useDebounced(f.q, 250);
  const [res, setRes] = useState(null);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [tagSet, setTagSet] = useState(null);
  const sentinel = useRef();

  useEffect(() => { localStorage.setItem(FILTER_KEY, JSON.stringify({ ...f, q: '' })); }, [f]);
  useEffect(() => { api('/api/recipes/tags?min_count=3').then((t) => setTagSet(new Set(t.map((x) => x.name)))).catch(() => {}); }, []);

  useRefresh(useCallback(() => setF((cur) => ({ ...cur })), []));
  const params = { q, tags: f.tags, max_min: f.max_min || undefined, min_rating: f.min_rating || undefined, sort: f.sort };
  useEffect(() => {
    setPage(1); setLoading(true);
    api('/api/recipes' + qs({ ...params, page: 1 })).then(setRes).catch((e) => toast(e.message)).finally(() => setLoading(false));
  }, [q, f.tags.join(','), f.max_min, f.min_rating, f.sort]);

  useEffect(() => {
    if (!sentinel.current || !res) return;
    const io = new IntersectionObserver((es) => {
      if (es[0].isIntersecting && !loading && res.items.length < res.total) {
        const next = page + 1; setLoading(true);
        api('/api/recipes' + qs({ ...params, page: next })).then((r) => { setRes({ ...r, items: [...res.items, ...r.items] }); setPage(next); }).catch((e) => toast(e.message)).finally(() => setLoading(false));
      }
    }, { rootMargin: '400px' });
    io.observe(sentinel.current);
    return () => io.disconnect();
  }, [res, page, loading]);

  return html`<div class="screen wide">
    <div class="topbar">
      <input type="search" placeholder="Search recipes, ingredients, authors…" value=${f.q} onInput=${(e) => setF({ ...f, q: e.target.value })} />
      <select style="width:auto" value=${f.sort} onChange=${(e) => setF({ ...f, sort: e.target.value })}>
        <option value="rating">Top rated</option><option value="time">Quickest</option><option value="added">Recently added</option><option value="newest">Newest</option><option value="title">A–Z</option>
      </select>
      <a class="btn icon" href="#/add" title="Add recipe">＋</a>
    </div>
    <${Filters} f=${f} setF=${setF} tags=${tagSet} />
    ${res && html`<p class="muted small">${res.total} recipe${res.total === 1 ? '' : 's'}</p>`}
    ${!res ? html`<${Spinner} />` : res.total === 0 ? html`<${Empty}>${f.q || f.tags.length || f.max_min || f.min_rating ? 'Nothing matches. Try fewer filters.' : html`No recipes yet. <a href="#/add">Add one</a>${upstream?.configured ? html` or <a href="#/pull">browse ${upstream.name}'s recipes</a>` : ''}.`}<//>` :
      html`<div class="grid">${res.items.map((r) => html`<${RecipeCard} r=${r} key=${r.id} />`)}</div>`}
    <div ref=${sentinel} style="height:1px"></div>
    ${loading && res && html`<${Spinner} />`}
  </div>`;
}
