import { html, useEffect, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';

export function minutes(m) {
  if (m == null) return '';
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} h ${r} min` : `${h} h`;
}

export function stars(r) {
  return r == null ? '' : `★ ${Number(r).toFixed(1)}`;
}

const FRACS = [[1/8,'⅛'],[1/4,'¼'],[1/3,'⅓'],[3/8,'⅜'],[1/2,'½'],[5/8,'⅝'],[2/3,'⅔'],[3/4,'¾'],[7/8,'⅞']];
export function fmtQty(q) {
  if (q == null) return '';
  if (q >= 10) return String(Math.round(q * 10) / 10).replace(/\.0$/, '');
  const whole = Math.floor(q + 1e-9), frac = q - whole;
  if (frac < 0.06) return String(whole);
  let best = FRACS[0], bestD = 9;
  for (const f of FRACS) { const d = Math.abs(f[0] - frac); if (d < bestD) { bestD = d; best = f; } }
  if (bestD > 0.07) return String(Math.round(q * 100) / 100);
  return (whole ? whole + ' ' : '') + best[1];
}

const COUNT_UNITS = new Set(['clove', 'can', 'bunch', 'sprig', 'stalk', 'slice', 'piece', 'head', 'package', 'stick', 'ear', 'leaf', 'sheet', 'jar', 'bottle', 'pinch', 'dash', 'handful', 'cup', 'pint', 'quart', 'gallon']);
export function unitLabel(unit, qty) {
  if (!unit) return '';
  if (qty > 1 && COUNT_UNITS.has(unit)) return unit === 'leaf' ? 'leaves' : unit + 's';
  return unit;
}

// Render an ingredient line scaled by `factor`; falls back to raw text when unscaled or unparsed.
export function scaledLine(ing, factor) {
  if (factor === 1 || ing.qty == null) return ing.raw_text;
  const q = (ing.qty_max || ing.qty) * factor;
  const amt = fmtQty(ing.qty * factor) + (ing.qty_max ? `–${fmtQty(ing.qty_max * factor)}` : '');
  const extra = (ing.amounts || []).slice(1).map((a) => a.text).join(', ');
  return [amt, unitLabel(ing.unit, q), ing.size, ing.item].filter(Boolean).join(' ') + (extra ? ` (${extra})` : '') + (ing.prep ? `, ${ing.prep}` : '') + (ing.note ? ` (${ing.note})` : '');
}

export function useHash() {
  const [hash, setHash] = useState(location.hash || '#/');
  useEffect(() => {
    const on = () => setHash(location.hash || '#/');
    addEventListener('hashchange', on);
    return () => removeEventListener('hashchange', on);
  }, []);
  return hash;
}

export function nav(path) { location.hash = path; }

// Toasts queue instead of overwriting each other (import warnings used to vanish under "Saved").
// A `match` toast jumps the queue. `action` = { label, fn } renders a button (used for Undo).
const toastQueue = [];
let toastTimer = null, toastShowing = false, toastNow = '';
export function toast(msg, kind = '', action = null) {
  const item = { msg, kind, action };
  if (kind !== 'match' && ((toastShowing && toastNow === msg) || toastQueue.some((t) => t.msg === msg))) return;
  if (kind === 'match') toastQueue.unshift(item); else toastQueue.push(item);
  if (!toastShowing || kind === 'match') showNextToast(kind === 'match');
}
function showNextToast(preempt = false) {
  if (!preempt && toastShowing) return;
  clearTimeout(toastTimer);
  const item = toastQueue.shift();
  let el = document.getElementById('toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; el.setAttribute('role', 'status'); el.setAttribute('aria-live', 'polite'); document.body.appendChild(el); }
  if (!item) { el.style.display = 'none'; toastShowing = false; return; }
  toastShowing = true; toastNow = item.msg;
  el.className = 'toast ' + item.kind;
  el.textContent = item.msg;
  el.onclick = null;
  if (item.action) {
    const b = document.createElement('button'); b.className = 'toast-action'; b.textContent = item.action.label;
    b.onclick = (e) => { e.stopPropagation(); clearTimeout(toastTimer); toastShowing = false; showNextToast(); item.action.fn(); };
    el.appendChild(b);
  } else if (item.kind === 'match') {
    el.onclick = () => { clearTimeout(toastTimer); toastShowing = false; showNextToast(); nav('#/matches'); };
  }
  el.style.display = '';
  const ms = item.action ? 5000 : item.kind === 'match' ? 3500 : 2200;
  toastTimer = setTimeout(() => { toastShowing = false; showNextToast(); }, ms);
}

export function vibrate(pattern) { try { navigator.vibrate && navigator.vibrate(pattern); } catch {} }

export const Spinner = () => html`<div class="spinner"></div>`;
export const Empty = ({ children }) => html`<div class="empty">${children}</div>`;

export function useDebounced(value, ms = 250) {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

export function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function mondayOf(dateStr) {
  const [y, m, d] = dateStr.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  const dow = (dt.getDay() + 6) % 7; // Monday = 0
  dt.setDate(dt.getDate() - dow);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
}

export function addDays(dateStr, n) {
  const [y, m, d] = dateStr.split('-').map(Number);
  const dt = new Date(y, m - 1, d + n);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
}

export function fmtDate(dateStr, opts = { weekday: 'short', month: 'short', day: 'numeric' }) {
  const [y, m, d] = dateStr.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, opts);
}

// Screens call useRefresh(reload): fires on pull-to-refresh, on the ↻ button, and when the app
// comes back to the foreground (the phone suspends the live event stream while backgrounded).
export function useRefresh(fn) {
  useEffect(() => {
    const on = () => fn();
    addEventListener('forkr:refresh', on);
    const vis = () => { if (document.visibilityState === 'visible') fn(); };
    document.addEventListener('visibilitychange', vis);
    return () => { removeEventListener('forkr:refresh', on); document.removeEventListener('visibilitychange', vis); };
  }, [fn]);
}
export function refreshNow() { dispatchEvent(new Event('forkr:refresh')); }

// Pull-to-refresh for standalone mode (no browser chrome there). Only when scrolled to the top.
export function installPullToRefresh() {
  let startY = null, pulling = false;
  const bar = document.createElement('div'); bar.id = 'ptr'; bar.textContent = '↓'; document.body.appendChild(bar);
  addEventListener('touchstart', (e) => {
    const onDeck = e.target.closest && e.target.closest('.deck-wrap, .deck-actions');
    if (window.scrollY <= 0 && !onDeck && !document.querySelector('.cook, .sheet')) { startY = e.touches[0].clientY; pulling = false; } else startY = null;
  }, { passive: true });
  addEventListener('touchmove', (e) => {
    if (startY == null) return;
    const dy = e.touches[0].clientY - startY;
    if (dy > 10 && window.scrollY <= 0) { pulling = dy > 80; bar.style.opacity = Math.min(1, dy / 80); bar.style.transform = `translate(-50%, ${Math.min(dy / 2, 48)}px) rotate(${pulling ? 180 : 0}deg)`; }
  }, { passive: true });
  addEventListener('touchend', () => {
    if (pulling) { bar.textContent = '↻'; refreshNow(); setTimeout(() => { bar.textContent = '↓'; }, 600); }
    bar.style.opacity = 0; bar.style.transform = 'translate(-50%, -40px)'; startY = null; pulling = false;
  });
}
