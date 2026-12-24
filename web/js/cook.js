import { html, useEffect, useRef, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { scaledLine } from '/js/util.js?v=__V__';

// Cook mode: one step at a time, big type, ingredient checklist, screen wake lock.
export function CookMode({ r, factor, servings, setServings, onClose }) {
  const [tab, setTab] = useState('steps');
  const [step, setStep] = useState(0);
  const [checked, setChecked] = useState(() => new Set());
  const lock = useRef(null);
  const steps = r.instructions;

  async function requestLock() {
    try { if ('wakeLock' in navigator && !lock.current) { lock.current = await navigator.wakeLock.request('screen'); lock.current.addEventListener('release', () => { lock.current = null; }); } } catch {}
  }
  useEffect(() => {
    requestLock();
    const onVis = () => { if (document.visibilityState === 'visible') requestLock(); };
    document.addEventListener('visibilitychange', onVis);
    const onKey = (e) => { if (e.key === 'ArrowRight') setStep((s) => Math.min(steps.length - 1, s + 1)); if (e.key === 'ArrowLeft') setStep((s) => Math.max(0, s - 1)); if (e.key === 'Escape') onClose(); };
    addEventListener('keydown', onKey);
    return () => { document.removeEventListener('visibilitychange', onVis); removeEventListener('keydown', onKey); try { lock.current?.release(); } catch {} };
  }, []);

  const toggle = (id) => setChecked((c) => { const n = new Set(c); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const s = steps[step];
  return html`<div class="cook" onClick=${requestLock}>
    <div class="head"><button class="btn icon" onClick=${onClose}>✕</button><h2>${r.title}</h2>
      <div class="seg"><button class=${tab === 'ings' ? 'on' : ''} onClick=${() => setTab('ings')}>Ingredients</button><button class=${tab === 'steps' ? 'on' : ''} onClick=${() => setTab('steps')}>Steps</button></div></div>
    ${tab === 'ings' ? html`<div class="body">
        <div class="row" style="margin-bottom:10px"><span class="muted">Servings</span><div class="stepper"><button onClick=${() => setServings(Math.max(1, servings - 1))}>−</button><span>${servings}</span><button onClick=${() => setServings(servings + 1)}>+</button></div></div>
        <ul class="ings">${r.ingredients.map((i) => html`<li key=${i.id} class=${checked.has(i.id) ? 'checked' : ''} onClick=${() => toggle(i.id)}><input type="checkbox" checked=${checked.has(i.id)} /><span>${scaledLine(i, factor)}</span></li>`)}</ul>
        ${r.extras?.length ? html`<div class="muted small" style="margin-top:14px">Also</div><ul class="ings">${r.extras.map((i) => html`<li key=${'x' + i.id} class=${checked.has('x' + i.id) ? 'checked' : ''} onClick=${() => toggle('x' + i.id)}><input type="checkbox" checked=${checked.has('x' + i.id)} /><span>${scaledLine(i, factor)}</span></li>`)}</ul>` : null}
      </div>`
      : html`<div class="body" onClick=${(e) => { const x = e.clientX / innerWidth; if (x > 0.7) setStep(Math.min(steps.length - 1, step + 1)); else if (x < 0.3) setStep(Math.max(0, step - 1)); }}>
        <div class="muted small">Step ${step + 1} of ${steps.length}</div>
        ${s ? html`<div class="step">${s.heading && html`<span class="heading">${s.heading}</span>`}${s.text}</div>` : html`<div class="empty">No steps recorded for this recipe.</div>`}
      </div>`}
    ${tab === 'steps' && html`<div class="dots">${steps.map((_, i) => html`<i class=${i === step ? 'on' : ''}></i>`)}</div>
      <div class="nav"><button class="btn" disabled=${step === 0} onClick=${() => setStep(step - 1)}>‹ Back</button>
        ${step < steps.length - 1 ? html`<button class="btn primary" onClick=${() => setStep(step + 1)}>Next ›</button>` : html`<button class="btn primary" onClick=${onClose}>Done ✓</button>`}</div>`}
  </div>`;
}
