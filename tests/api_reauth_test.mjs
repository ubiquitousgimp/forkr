// node tests/api_reauth_test.mjs  — what api() does when the Cloudflare Access login has expired.
// Access answers a signed-out request with a redirect to its login page; a background fetch cannot follow
// it, so the call just throws. api() has to tell that apart from "no network" and get the person signed in.
import assert from 'node:assert/strict';

const store = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
const events = [];
let reloads = 0, online = true, active = null, now = 1_000_000;
globalThis.sessionStorage = store(); globalThis.localStorage = store();
globalThis.location = { hash: '#/library', reload: () => { reloads++; } };
globalThis.document = { get activeElement() { return active; } };
Object.defineProperty(globalThis, 'navigator', { value: { get onLine() { return online; } }, configurable: true });
globalThis.dispatchEvent = (e) => { events.push(e.type); return true; };
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
Date.now = () => now;

// mode: 'signedout' = Access redirects everything; 'down' = nothing answers; 'ok' = the app answers;
// 'nosession' = the app's own sign-in (FORKR_AUTH=password) answers 401 because the session ended.
let mode = 'ok'; const calls = [];
globalThis.fetch = async (path, opts = {}) => {
  calls.push(`${opts.method || 'GET'} ${path}${opts.redirect === 'manual' ? ' (manual)' : ''}`);
  if (mode === 'down') throw new TypeError('Failed to fetch');
  if (mode === 'signedout') { if (opts.redirect === 'manual') return { type: 'opaqueredirect', status: 0, ok: false }; throw new TypeError('Failed to fetch'); }
  if (mode === 'nosession') return { type: 'basic', status: 401, ok: false, statusText: 'Unauthorized', headers: { get: () => null }, json: async () => ({ detail: 'no identity: sign in at /login' }) };
  return { type: 'basic', status: 200, ok: true, headers: { get: () => null }, json: async () => ({ fine: true }) };
};
const { api, signIn, restoreRoute, checkSignIn } = await import('../web/js/api.js');
const fails = async (p, o) => { try { await api(p, o); } catch (e) { return e; } assert.fail('expected api() to throw'); };
const reset = () => { calls.length = 0; events.length = 0; reloads = 0; };

// 1. Signed in: nothing special.
assert.deepEqual(await api('/api/recipes?q=x'), { fine: true }); assert.equal(reloads, 0);

// 2. Signed out, reading, not typing: reload once so Cloudflare can sign the person back in.
reset(); mode = 'signedout';
let e = await fails('/api/plan');
assert.equal(e.signedOut, true); assert.equal(e.status, 401); assert.match(e.message, /sign-in expired/i);
assert.equal(reloads, 1); assert.deepEqual(events, []);
assert.ok(calls.some((c) => c.includes('(manual)')), 'probes with redirect: manual');
assert.equal(JSON.parse(sessionStorage.getItem('forkr.return.v1')).hash, '#/library', 'remembers the screen');

// 3. Still signed out seconds later: no reload loop, ask instead.
reset(); now += 5_000;
e = await fails('/api/plan');
assert.equal(reloads, 0); assert.deepEqual(events, ['forkr:signedout']); assert.equal(e.signedOut, true);

// 4. Signed out while typing (the search box): never reload under someone's fingers, ask instead.
reset(); now += 120_000; active = { tagName: 'INPUT' };
e = await fails('/api/recipes?q=tantanmen');
assert.equal(reloads, 0); assert.deepEqual(events, ['forkr:signedout']); assert.match(e.message, /sign-in expired/i);

// 5. Signed out during a write: the write is not retried, so ask instead of reloading.
reset(); active = null;
e = await fails('/api/grocery/items', { method: 'POST', body: { item: 'leeks' } });
assert.equal(reloads, 0); assert.deepEqual(events, ['forkr:signedout']);

// 6. Tapping "Sign in" reloads even inside the one-minute guard.
reset(); signIn(); assert.equal(reloads, 1);

// 7. Server really unreachable: old message, no reload, no prompt.
reset(); mode = 'down'; now += 120_000;
e = await fails('/api/plan');
assert.equal(e.message, 'Cannot reach __APP__'); assert.equal(e.status, 0); assert.equal(e.signedOut, undefined);
assert.equal(reloads, 0); assert.deepEqual(events, []);

// 8. Offline: no probe at all.
reset(); online = false;
e = await fails('/api/plan');
assert.equal(e.message, 'You are offline'); assert.equal(calls.length, 1);
online = true;

// 9. Coming back to the app: one quiet check signs the person in before they touch anything.
reset(); mode = 'signedout'; now += 120_000;
await checkSignIn(); assert.equal(reloads, 1);
reset(); now += 30_000; await checkSignIn(); assert.equal(calls.length, 0, 'checks are spaced out');
reset(); mode = 'ok'; now += 3_600_000; await checkSignIn(); assert.equal(reloads, 0); assert.equal(calls.length, 1);

// 10. After the login round trip the app lands on "/", so go back to the remembered screen (once, if recent).
sessionStorage.setItem('forkr.return.v1', JSON.stringify({ hash: '#/recipe/642', t: now })); location.hash = '';
restoreRoute(); assert.equal(location.hash, '#/recipe/642'); assert.equal(sessionStorage.getItem('forkr.return.v1'), null);
sessionStorage.setItem('forkr.return.v1', JSON.stringify({ hash: '#/plan', t: now - 3_600_000 })); location.hash = '';
restoreRoute(); assert.equal(location.hash, '', 'a stale one is ignored');
sessionStorage.setItem('forkr.return.v1', JSON.stringify({ hash: '#/plan', t: now })); location.hash = '#/grocery';
restoreRoute(); assert.equal(location.hash, '#/grocery', 'never overrides a screen the URL already names');

// 11. The app's own sign-in: the session ended. A read reloads (the server then shows /login); a save asks.
reset(); mode = 'nosession'; now += 3_600_000; location.hash = '#/plan';
e = await fails('/api/plan');
assert.equal(e.status, 401); assert.equal(e.signedOut, true); assert.equal(reloads, 1); assert.deepEqual(events, []);
assert.equal(JSON.parse(sessionStorage.getItem('forkr.return.v1')).hash, '#/plan');
reset(); now += 5_000;
e = await fails('/api/plan'); assert.equal(reloads, 0, 'no reload loop'); assert.deepEqual(events, ['forkr:signedout']);
reset(); now += 3_600_000;
e = await fails('/api/grocery/items', { method: 'POST', body: { name: 'eggs' } });
assert.equal(reloads, 0, 'a save is never thrown away by a reload'); assert.deepEqual(events, ['forkr:signedout']);

console.log('api reauth: all checks passed');
