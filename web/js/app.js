import { html, render, useEffect, useState, createContext, useContext } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api, PROFILE_KEY, SIGNED_OUT_MSG, signIn, restoreRoute, checkSignIn } from '/js/api.js?v=__V__';
import { useHash, toast, installPullToRefresh } from '/js/util.js?v=__V__';
import { Library } from '/js/library.js?v=__V__';
import { Recipe } from '/js/recipe.js?v=__V__';
import { Deck } from '/js/deck.js?v=__V__';
import { Matches } from '/js/deck.js?v=__V__';
import { Plan } from '/js/plan.js?v=__V__';
import { Grocery } from '/js/grocery.js?v=__V__';
import { AddRecipe } from '/js/add.js?v=__V__';
import { Settings } from '/js/settings.js?v=__V__';
import { Pull } from '/js/pull.js?v=__V__';

export const BUILD = '__V__';
export const App = createContext(null);
export const useApp = () => useContext(App);

const TABS = [
  ['#/deck', '🔥', 'Swipe'], ['#/matches', '💚', 'Matches'], ['#/library', '📖', 'Library'], ['#/plan', '📅', 'Plan'], ['#/grocery', '🛒', 'Grocery'],
];

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme === 'auto' ? '' : theme;
  if (theme === 'auto') delete document.documentElement.dataset.theme;
}

const NEW_EMOJIS = ['🍳', '🥑', '🌶️', '🍕', '🥐', '🍜', '🧁', '🥩', '🍣', '🥦', '🍋', '🧀'];
function ProfilePicker({ users, accessEmail, canCreate, asFamily, onPick, onCreate }) {
  const [name, setName] = useState('');
  const [emoji, setEmoji] = useState('🍳');
  const [busy, setBusy] = useState(false);
  const open = users.filter((u) => !accessEmail || !u.claimed);
  async function create(e) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try { await onCreate({ name: name.trim(), emoji }); } catch (err) { toast(err.message); } finally { setBusy(false); }
  }
  return html`<div class="profile-pick">
    <img class="brand" src="/icons/icon-192.png?v=__V__" alt="" width="88" height="88" />
    <h1>${open.length || !canCreate ? "Who's cooking?" : 'Welcome to __APP__'}</h1>
    ${open.length ? html`<div class="who">${open.map((u) => html`
      <button style=${{ borderColor: u.color }} onClick=${() => onPick(u)}>${u.emoji}<span>${u.name}</span></button>`)}</div>` : null}
    ${canCreate && html`<form class="new-profile" onSubmit=${create}>
      <p class="muted" style="margin:0">${open.length ? 'Or make your own profile:' : 'Make your profile to get started.'}</p>
      ${asFamily && html`<p class="muted small" style="margin:0;text-align:center">You're joining ${users.filter((u) => u.is_household).map((u) => u.name).join(' and ')}'s kitchen. You can browse, cook, plan and shop, and your likes show up for them. Matches stay between the two of them unless you change that in Settings.</p>`}
      <input type="text" placeholder="Your name" maxlength="24" value=${name} onInput=${(e) => setName(e.target.value)} />
      <div class="chips" style="flex-wrap:wrap;justify-content:center">${NEW_EMOJIS.map((x) => html`<button type="button" class=${'chip ' + (emoji === x ? 'on' : '')} onClick=${() => setEmoji(x)}>${x}</button>`)}</div>
      <button class="btn primary" type="submit" disabled=${busy || !name.trim()}>${busy ? '…' : 'Start cooking'}</button></form>`}
    ${!open.length && !canCreate && html`<p class="muted">There's no free profile for this login. Ask whoever runs this __APP__.</p>`}
    ${accessEmail && html`<p class="muted small">Signed in as ${accessEmail.replace(/@local$/, '')}. Your profile is remembered for this login.</p>`}
  </div>`;
}

function Main() {
  const hash = useHash();
  const [me, setMe] = useState(null);       // {user, access_email}
  const [users, setUsers] = useState([]);
  const [upstream, setUpstream] = useState(null); // {configured, name, sharing_with}: the linked household, if any
  const [ready, setReady] = useState(false);
  const [theme, setTheme] = useState(localStorage.getItem('forkr.theme') || 'auto');

  useEffect(() => { applyTheme(theme); localStorage.setItem('forkr.theme', theme); }, [theme]);

  async function load() {
    const [who, us] = await Promise.all([api('/api/users/me'), api('/api/users')]);
    setUsers(us);
    api('/api/upstream').then(setUpstream).catch(() => {});
    if (who.user) localStorage.setItem(PROFILE_KEY, JSON.stringify({ id: who.user.id, name: who.user.name }));
    setMe(who);
    setReady(true);
  }
  useEffect(() => { load().catch((e) => { toast('Cannot reach __APP__: ' + e.message); setReady(true); }); }, []);

  async function pick(u) {
    if (me?.access_email) {
      // Production: the choice is bound server-side to the verified login, once. A claimed profile can't be taken.
      try { await api('/api/users/claim', { method: 'POST', body: { user_id: u.id } }); } catch (e) { toast(e.message); return; }
    }
    localStorage.setItem(PROFILE_KEY, JSON.stringify({ id: u.id, name: u.name }));
    setMe({ ...me, user: u });
  }
  // Only meaningful for a dev server (FORKR_AUTH=off); with Access the login decides the profile.
  const switchProfile = me?.auth === 'dev' ? () => { localStorage.removeItem(PROFILE_KEY); setMe({ ...me, user: null }); } : null;

  if (!ready) return html`<div class="spinner"></div>`;
  async function create(body) {
    const u = await api('/api/users', { method: 'POST', body });
    localStorage.setItem(PROFILE_KEY, JSON.stringify({ id: u.id, name: u.name }));  // dev servers identify by this; with Access the login does
    await load();
  }
  if (!me?.user) return html`<${ProfilePicker} users=${users} accessEmail=${me?.access_email} canCreate=${me?.can_create} asFamily=${me?.as_family} onPick=${pick} onCreate=${create} />`;

  const ctx = { me: me.user, users, upstream, refreshUsers: load, switchProfile, accessEmail: me.access_email, theme, setTheme,
    // "Partner" only exists when exactly one other person's likes count; otherwise screens say "they".
    partner: ((o) => (o.length === 1 ? o[0] : null))(users.filter((u) => u.is_household && u.id !== me.user.id)) };
  const [, route, arg] = hash.match(/^#\/([^/]*)\/?([^/?]*)/) || [];
  let screen;
  switch (route) {
    case 'recipe': screen = html`<${Recipe} id=${Number(arg)} key=${arg} />`; break;
    case 'cook': screen = html`<${Recipe} id=${Number(arg)} cook=${true} key=${arg} />`; break;
    case 'matches': screen = html`<${Matches} />`; break;
    case 'library': screen = html`<${Library} />`; break;
    case 'plan': screen = html`<${Plan} week=${arg} />`; break;
    case 'grocery': screen = html`<${Grocery} week=${arg} />`; break;
    case 'add': screen = html`<${AddRecipe} id=${arg ? Number(arg) : null} key=${arg || 'new'} />`; break;
    case 'settings': screen = html`<${Settings} />`; break;
    case 'pull': screen = html`<${Pull} />`; break;
    default: screen = html`<${Deck} />`;
  }
  const active = '#/' + (route || 'deck');
  return html`<${App.Provider} value=${ctx}>
    ${screen}
    <nav class="tabbar">${TABS.map(([h, ico, label]) => html`<a href=${h} class=${active === h ? 'active' : ''}><span class="ico">${ico}</span>${label}</a>`)}</nav>
  <//>`;
}

// Cloudflare login expired (see api.js). Where a reload could lose something, api() asks instead of
// reloading: show the button. And check on every return to the app, so the sign-in usually happens
// before anyone notices.
addEventListener('forkr:signedout', () => toast(SIGNED_OUT_MSG, '', { label: 'Sign in', fn: signIn }));
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') checkSignIn(); });
installPullToRefresh();
restoreRoute();
render(html`<${Main} />`, document.getElementById('app'));
