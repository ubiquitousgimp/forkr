// Thin fetch wrapper. Identity comes from the sign-in session (the app's own cookie, or the Cloudflare
// Access JWT) on every request;
// X-Forkr-User (the chosen profile) is only honoured by a dev server started with FORKR_AUTH=off.
export const PROFILE_KEY = 'forkr.profile.v1';

// Remembered across reloads: a server that kept answering 401 would otherwise reload the page forever.
const REAUTH_KEY = 'forkr.reauth.v1';
let lastReauth = (() => { try { return Number(sessionStorage.getItem(REAUTH_KEY)) || 0; } catch { return 0; } })();

// Same idea for the edge "down for maintenance" page (deploy/maintenance-worker.js): see api() below.
const MAINT_KEY = 'forkr.maint.v1';
let lastMaint = (() => { try { return Number(sessionStorage.getItem(MAINT_KEY)) || 0; } catch { return 0; } })();
const typing = () => { const a = document.activeElement; return !!a && (a.tagName === 'INPUT' || a.tagName === 'TEXTAREA' || a.isContentEditable); };

// --- Cloudflare Access login expired ---------------------------------------------------------------
// Access answers a signed-out request at the edge with a 302 to its login page. A background fetch cannot
// follow that (cross-origin, no CORS), so it just throws like a dead network, and the 401 handling in
// api() never runs because the request never reaches the app. An app left open past the session length
// (30 days) therefore failed quietly until it was force-quit. The probe below tells the two apart.
const RETURN_KEY = 'forkr.return.v1';
export const SIGNED_OUT_MSG = 'Your sign-in expired.';
let lastCheck = 0;

// HEAD skips the service worker (it only handles GETs) and redirect: 'manual' turns Access's redirect into
// an 'opaqueredirect' response instead of an exception. Anything else (an answer, or no answer) = not this.
async function signedOut() {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 8000);
  try { return (await fetch('/healthz', { method: 'HEAD', redirect: 'manual', cache: 'no-store', signal: ctl.signal })).type === 'opaqueredirect'; }
  catch { return false; }
  finally { clearTimeout(timer); }
}

// A full navigation is what lets Cloudflare sign the person in again (usually without asking anything).
// The login round trip can drop the #/screen part of the address, so remember it for restoreRoute().
export function signIn() {
  lastReauth = Date.now();
  try { sessionStorage.setItem(REAUTH_KEY, String(lastReauth)); sessionStorage.setItem(RETURN_KEY, JSON.stringify({ hash: location.hash, t: lastReauth })); } catch {}
  location.reload();
}

// Reload by itself only when nothing can be lost: a read, nobody typing, and not twice in a minute (a
// login that fails must not loop). Otherwise the app shows a "Sign in" button (app.js listens for this).
function wantSignIn(method) {
  if (method === 'GET' && !typing() && Date.now() - lastReauth > 60000) signIn();
  else dispatchEvent(new CustomEvent('forkr:signedout'));
}

// Called once at start-up: back to the screen the person was on before signIn(), if the address lost it.
export function restoreRoute() {
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(RETURN_KEY) || 'null'); sessionStorage.removeItem(RETURN_KEY); } catch {}
  if (saved?.hash && Date.now() - saved.t < 600000 && (!location.hash || location.hash === '#/')) location.hash = saved.hash;
}

// Called when the app comes back to the foreground: sign in before the person runs into a failed request.
export async function checkSignIn() {
  if (!navigator.onLine || Date.now() - lastCheck < 300000) return;
  lastCheck = Date.now();
  if (await signedOut()) wantSignIn('GET');
}

export function currentProfileId() {
  try { return JSON.parse(localStorage.getItem(PROFILE_KEY) || 'null')?.id || null; } catch { return null; }
}

export async function api(path, { method = 'GET', body, headers = {}, timeout = 30000 } = {}) {
  const h = { Accept: 'application/json', ...headers };
  const pid = currentProfileId();
  if (pid) h['X-Forkr-User'] = String(pid);
  if (body !== undefined) h['Content-Type'] = 'application/json';
  // Every call has a budget: a wedged tunnel used to leave buttons stuck on "…" forever.
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout);
  let res;
  try { res = await fetch(path, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body), signal: ctl.signal }); }
  catch (e) {
    clearTimeout(timer);
    if (e.name !== 'AbortError' && navigator.onLine && await signedOut()) {
      wantSignIn(method);
      const err = new Error(SIGNED_OUT_MSG); err.status = 401; err.signedOut = true; throw err;
    }
    const err = new Error(e.name === 'AbortError' ? `No answer after ${Math.round(timeout / 1000)} s` : navigator.onLine ? 'Cannot reach __APP__' : 'You are offline');
    err.status = 0; throw err;
  } finally { clearTimeout(timer); }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch {}
    const err = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    err.status = res.status;
    // Access session expired / cookie gone: a full navigation lets Cloudflare re-authenticate (Google is
    // usually silent). Only for GETs, so a queued write isn't lost mid-flight, and at most once a minute.
    // With the app's own sign-in the same navigation lands on /login.
    if (res.status === 401 && /identity|expired/i.test(err.message)) { err.signedOut = true; wantSignIn(method); }
    // The server is off and Cloudflare is answering with the maintenance page (marked X-Maintenance). An
    // app that was already open only ever sees failed API calls, so navigate once: the reload shows that
    // page, which brings the app back by itself. GETs only, never while someone is typing, at most every 20 s.
    if (res.status === 503 && res.headers.get('X-Maintenance') && method === 'GET' && !typing() && Date.now() - lastMaint > 20000) {
      lastMaint = Date.now(); try { sessionStorage.setItem(MAINT_KEY, String(lastMaint)); } catch {}
      location.reload();
    }
    throw err;
  }
  if (res.status === 204) return null;
  return res.json();
}

export function qs(params) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue;
    p.set(k, Array.isArray(v) ? v.join(',') : String(v));
  }
  const s = p.toString();
  return s ? '?' + s : '';
}
