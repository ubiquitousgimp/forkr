import { html, useEffect, useRef, useState } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { api } from '/js/api.js?v=__V__';
import { Spinner, toast, nav } from '/js/util.js?v=__V__';
import { useApp } from '/js/app.js?v=__V__';
import { parsePasted } from '/js/paste.js?v=__V__';

const EMPTY = { title: '', description: '', author: '', source_url: '', image_source_url: '', prep_min: null, cook_min: null, total_min: null,
  yield_text: '', servings: null, ingredients: [], instructions: [], tags: [], cuisine: '' };

// ingredients: one per line. steps: one per line; a line starting with "## " becomes a section heading.
const stepsToText = (steps) => steps.map((s) => (s.heading ? `## ${s.heading}\n` : '') + s.text).join('\n');
function textToSteps(text) {
  const out = []; let heading = null;
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith('## ')) { heading = line.slice(3).trim(); continue; }
    out.push({ heading, text: line.replace(/^\d+[.)]\s*/, '') }); heading = null;
  }
  return out;
}

// Paste any text containing recipe links (a list from a saved-recipes page, an email, notes): every link is
// imported in turn. Links already in the library are skipped, so pasting the same list twice is harmless.
function BulkImport({ onClose }) {
  const [text, setText] = useState('');
  const [run, setRun] = useState(null);   // {done, total, added, exists, failed: [{url, why}]}
  const stop = useRef(false);
  const urls = [...new Set((text.match(/https?:\/\/[^\s<>"')\]]+/g) || []).map((u) => u.replace(/[.,;]+$/, '')))];
  async function start() {
    stop.current = false;
    const st = { done: 0, total: urls.length, added: 0, exists: 0, failed: [], running: true };
    setRun({ ...st });
    for (const url of urls) {
      if (stop.current) break;
      try {
        const r = await api('/api/import/quick', { method: 'POST', body: { url }, timeout: 95000 });
        if (r.status === 'added') st.added++; else if (r.status === 'exists') st.exists++; else st.failed.push({ url, why: r.warnings.join('; ') });
      } catch (e) {
        st.failed.push({ url, why: e.message });
        if (e.status === 0 && !navigator.onLine) break;
      }
      st.done++; setRun({ ...st, failed: [...st.failed] });
    }
    st.running = false; setRun({ ...st, failed: [...st.failed] });
    toast(`${st.added} added, ${st.exists} already in your library${st.failed.length ? `, ${st.failed.length} failed` : ''}`);
  }
  return html`<div class="note">
    <div class="row" style="justify-content:space-between"><b>Paste several links</b><button class="btn sm icon" aria-label="Close" disabled=${run?.running} onClick=${onClose}>✕</button></div>
    <p class="muted small" style="margin:4px 0">One per line, or any text with links in it. Each recipe is fetched and saved with its photo; ones you already have are skipped.</p>
    <textarea rows="6" placeholder="https://example.com/recipes/…" value=${text} disabled=${run?.running} onInput=${(e) => setText(e.target.value)}></textarea>
    <div class="row" style="margin-top:6px">
      ${run?.running ? html`<button class="btn sm danger" onClick=${() => { stop.current = true; }}>Stop</button>`
        : html`<button class="btn primary sm" disabled=${!urls.length} onClick=${start}>Import ${urls.length || ''} link${urls.length === 1 ? '' : 's'}</button>`}
      ${run && html`<span class="small">${run.done} of ${run.total} · ${run.added} added · ${run.exists} already had${run.failed.length ? ` · ${run.failed.length} failed` : ''}</span>`}</div>
    ${run && !run.running && run.failed.length ? html`<details style="margin-top:6px"><summary class="small">Links that didn't import (${run.failed.length})</summary>
      ${run.failed.map((f) => html`<p class="small" style="margin:4px 0;word-break:break-all">${f.url}<br /><span class="muted">${f.why}</span></p>`)}</details>` : null}
  </div>`;
}

// Paste a recipe someone (or an assistant) wrote out: JSON in the documented shape, or ordinary recipe text.
// It only fills in the form; nothing is saved until the person has looked it over.
function PasteRecipe({ onRecipe, onClose }) {
  const [text, setText] = useState('');
  function go() {
    const got = parsePasted(text);
    if (!got) { toast("Couldn't find a recipe in that. It needs a title plus ingredients or steps."); return; }
    if (got.more) toast(`That paste has ${got.more + 1} recipes. Loaded the first; paste the others one at a time.`);
    onRecipe(got.recipe);
  }
  return html`<div class="note">
    <div class="row" style="justify-content:space-between"><b>Paste a recipe</b><button class="btn sm icon" aria-label="Close" onClick=${onClose}>✕</button></div>
    <p class="muted small" style="margin:4px 0">Paste a recipe as text: one Claude wrote out from a photo, or copied from a message or a document. You can check and edit it before it is saved.</p>
    <textarea rows="7" placeholder="Paste the recipe here…" value=${text} onInput=${(e) => setText(e.target.value)}></textarea>
    <div class="row" style="margin-top:6px"><button class="btn primary sm" disabled=${!text.trim()} onClick=${go}>Fill in the form</button></div>
  </div>`;
}

// For people who use Claude (or another assistant): the app serves its own step-by-step instructions, so an
// assistant looking at this page can find and follow them, and a person can copy them into a chat.
function ClaudeHelp({ onClose }) {
  const TASKS = [
    ['photo-recipe-for-claude', 'Add a recipe from a photo', 'Give Claude a photo of a cookbook page, a recipe card or a handwritten recipe. It writes the recipe out; you paste it under “Paste a recipe”, or Claude saves it for you if it is driving Chrome.'],
    ['import-for-claude', 'Import your saved recipes from a website', 'With the Chrome extension, Claude can collect everything you saved on a recipe site and import the lot. Sign in to both sites in Chrome first.'],
  ];
  async function copy(name) {
    try {
      await navigator.clipboard.writeText(await (await fetch(`/help/${name}.md`)).text());
      toast('Instructions copied. Paste them to Claude.');
    } catch { toast('Could not copy. Open the instructions and copy from there.'); }
  }
  return html`<div class="note" id="assistant-instructions">
    <div class="row" style="justify-content:space-between"><b>Using Claude with __APP__</b><button class="btn sm icon" aria-label="Close" onClick=${onClose}>✕</button></div>
    ${TASKS.map(([name, title, blurb]) => html`<div style="margin:10px 0" key=${name}>
      <b class="small">${title}</b><p class="small" style="margin:2px 0 6px">${blurb}</p>
      <div class="row"><button class="btn sm primary" onClick=${() => copy(name)}>Copy instructions for Claude</button>
        <a class="btn sm" href=${`/help/${name}.md`} target="_blank" rel="noopener">Open instructions</a></div></div>`)}
    <p class="muted small" style="margin:8px 0 0">Assistants: step-by-step instructions for this app are at ${TASKS.map(([name], i) => html`${i ? ' and ' : ''}<a href=${`/help/${name}.md`} target="_blank" rel="noopener">${location.origin}/help/${name}.md</a>`)}.</p>
  </div>`;
}

function Field({ label, children }) { return html`<label style="display:block;margin:10px 0"><span class="muted small">${label}</span>${children}</label>`; }

export function AddRecipe({ id }) {
  const { me, upstream } = useApp();
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState(id ? null : { ...EMPTY });
  const [ingText, setIngText] = useState('');
  const [stepText, setStepText] = useState('');
  const [tagText, setTagText] = useState('');
  const [existing, setExisting] = useState(null);
  const [warnings, setWarnings] = useState([]);
  const [mode, setMode] = useState(id ? 'edit' : 'url'); // url | form | edit
  const [currentImage, setCurrentImage] = useState(null);
  const [bulk, setBulk] = useState(false);
  const [help, setHelp] = useState(false);
  const [paste, setPaste] = useState(false);
  const fileRef = useRef();

  function loadForm(r) {
    setForm({ ...EMPTY, ...r, tags: (r.tags || []).map((t) => (typeof t === 'string' ? t : t.name || t[0])) });
    setIngText((r.ingredients || []).map((i) => (typeof i === 'string' ? i : i.raw_text)).join('\n'));
    setStepText(stepsToText(r.instructions || []));
    setTagText((r.tags || []).map((t) => (typeof t === 'string' ? t : t.name || t[0])).join(', '));
  }
  useEffect(() => { if (id) api('/api/recipes/' + id).then((r) => { loadForm(r); setCurrentImage(r.image); }); }, [id]);

  async function fetchUrl(e) {
    e?.preventDefault();
    if (!url.trim()) return;
    setBusy(true); setWarnings([]); setExisting(null);
    try {
      // Cloudflare drops requests at 100 s; the server budgets a direct fetch + the FlareSolverr fallback under that.
      const res = await api('/api/import/url', { method: 'POST', body: { url: url.trim() }, timeout: 95000 });
      loadForm(res.recipe); setWarnings(res.warnings); setExisting(res.existing); setMode('form');
    } catch (err) {
      const msg = err.status === 0 && /No answer/.test(err.message) ? 'The site took too long (blocked or very slow). Try again in a minute, or use “Type it in”.' : err.message;
      setWarnings([msg]); toast(msg);
    } finally { setBusy(false); }
  }
  async function save(updateId) {
    const recipe = { ...form, ingredients: ingText.split('\n').map((s) => s.trim()).filter(Boolean), instructions: textToSteps(stepText),
      tags: tagText.split(',').map((s) => s.trim()).filter(Boolean), servings: form.servings ? Number(form.servings) : null,
      prep_min: form.prep_min ? Number(form.prep_min) : null, cook_min: form.cook_min ? Number(form.cook_min) : null, total_min: form.total_min ? Number(form.total_min) : null };
    for (const k of ['nutrition', 'notes', 'image', 'thumb', 'original_image', 'id', 'added_at', 'updated_at', 'added_by', 'needs_review', 'archived', 'source_site', 'image_path']) delete recipe[k];
    if (!recipe.title.trim()) { toast('Give it a title'); return; }
    setBusy(true);
    try {
      const res = await api('/api/import/confirm', { method: 'POST', body: { recipe, update_id: updateId || null } });
      for (const w of res.warnings) toast(w);
      const file = fileRef.current?.files?.[0];
      // The recipe is saved at this point: a failed photo upload must not leave the form up (a second Save would duplicate it).
      if (file) { try { await uploadFile(res.recipe.id, file); } catch { toast('Saved, but the photo upload failed. Add it again from Edit.'); } }
      toast(updateId ? 'Saved' : 'Recipe added');
      nav('#/recipe/' + res.recipe.id);
    } catch (err) { toast(err.message); } finally { setBusy(false); }
  }
  async function uploadFile(recipeId, file) {
    const fd = new FormData(); fd.append('file', file);
    const res = await fetch(`/api/recipes/${recipeId}/image`, { method: 'POST', body: fd });
    if (!res.ok) throw new Error('upload failed');
    if (id) setCurrentImage((await res.json()).image);
  }
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return html`<div class="screen">
    <div class="topbar"><button class="btn icon" onClick=${() => history.back()}>‹</button><h1>${id ? 'Edit recipe' : 'Add recipe'}</h1></div>
    ${!id && html`<form class="row" onSubmit=${fetchUrl} style="margin-bottom:10px">
      <input type="url" placeholder="Paste a recipe URL…" value=${url} onInput=${(e) => setUrl(e.target.value)} class="grow" style="width:auto" inputmode="url" />
      <button class="btn primary" type="submit" disabled=${busy}>${busy ? '…' : 'Fetch'}</button>
      ${mode === 'url' && html`<button class="btn" type="button" onClick=${() => { setForm({ ...EMPTY }); setMode('form'); }}>Type it in</button>`}</form>`}
    ${!id && mode === 'url' && html`<p class="row">${!paste && html`<button class="btn" onClick=${() => setPaste(true)}>📋 Paste a recipe</button>`}
      ${!bulk && html`<button class="btn" onClick=${() => setBulk(true)}>🔗 Paste several links</button>`}
      ${upstream?.configured && html`<a class="btn" href="#/pull">📚 Browse ${upstream.name}'s recipes</a>`}
      ${!help && html`<button class="btn" onClick=${() => setHelp(true)}>🤖 Using Claude?</button>`}</p>`}
    ${!id && mode === 'url' && paste && html`<${PasteRecipe} onClose=${() => setPaste(false)} onRecipe=${(r) => { loadForm(r); setWarnings([]); setExisting(null); setPaste(false); setMode('form'); toast('Check it against the original, add a photo, then save'); }} />`}
    ${!id && mode === 'url' && help && html`<${ClaudeHelp} onClose=${() => setHelp(false)} />`}
    ${!id && mode === 'url' && bulk && html`<${BulkImport} onClose=${() => setBulk(false)} />`}
    ${busy && !form && html`<${Spinner} />`}
    ${mode === 'url' && !busy && html`<p class="muted small">Works with most recipe sites (schema.org). Paywalled or login-only pages won't fetch; use “Type it in” for those. The photo is downloaded and kept locally.</p>`}
    ${warnings.map((w) => html`<p class="small" style="color:var(--nope)">⚠︎ ${w}</p>`)}
    ${existing && html`<div class="note"><b>Already in your library:</b> ${existing.title}. <button class="btn sm" onClick=${() => save(existing.id)}>Update it</button> or <a href=${'#/recipe/' + existing.id}>open it</a>.</div>`}
    ${(mode === 'form' || mode === 'edit') && form && html`<div>
      ${(form.image_source_url || currentImage) && html`<div class="hero" style="aspect-ratio:16/7"><img src=${currentImage || form.image_source_url} alt="" onError=${(e) => { e.target.style.display = 'none'; }} /></div>`}
      <${Field} label="Title"><input type="text" value=${form.title} onInput=${set('title')} /><//>
      <${Field} label="Photo URL"><input type="url" value=${form.image_source_url || ''} onInput=${set('image_source_url')} placeholder="https://…jpg" /><//>
      <${Field} label="…or upload / take a photo"><input type="file" accept="image/*" ref=${fileRef} /><//>
      <div class="row"><${Field} label="Total min"><input type="number" inputmode="numeric" value=${form.total_min ?? ''} onInput=${set('total_min')} style="width:90px" /><//>
        <${Field} label="Prep min"><input type="number" inputmode="numeric" value=${form.prep_min ?? ''} onInput=${set('prep_min')} style="width:90px" /><//>
        <${Field} label="Cook min"><input type="number" inputmode="numeric" value=${form.cook_min ?? ''} onInput=${set('cook_min')} style="width:90px" /><//></div>
      <div class="row"><${Field} label="Yield"><input type="text" value=${form.yield_text || ''} onInput=${set('yield_text')} placeholder="4 servings" style="width:160px" /><//>
        <${Field} label="Servings"><input type="number" inputmode="numeric" value=${form.servings ?? ''} onInput=${set('servings')} style="width:90px" /><//></div>
      <${Field} label="Ingredients (one per line)"><textarea rows="8" value=${ingText} onInput=${(e) => setIngText(e.target.value)}></textarea><//>
      <${Field} label="Steps (one per line; start a line with ## for a section heading)"><textarea rows="10" value=${stepText} onInput=${(e) => setStepText(e.target.value)}></textarea><//>
      <${Field} label="Description"><textarea rows="3" value=${form.description || ''} onInput=${set('description')}></textarea><//>
      <div class="row"><${Field} label="Author"><input type="text" value=${form.author || ''} onInput=${set('author')} /><//><${Field} label="Cuisine"><input type="text" value=${form.cuisine || ''} onInput=${set('cuisine')} /><//></div>
      <${Field} label="Tags (comma separated)"><input type="text" value=${tagText} onInput=${(e) => setTagText(e.target.value)} placeholder="weeknight, vegetarian" /><//>
      <${Field} label="Source URL"><input type="url" value=${form.source_url || ''} onInput=${set('source_url')} /><//>
      <div class="row" style="margin:14px 0 30px">
        <button class="btn primary" disabled=${busy} onClick=${() => save(id || null)}>${busy ? 'Saving…' : id ? 'Save changes' : existing ? 'Save as a copy' : 'Save recipe'}</button>
        <button class="btn" onClick=${() => history.back()}>Cancel</button></div>
    </div>`}
  </div>`;
}
