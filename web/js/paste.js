// Turn a pasted block of text into a recipe for the Add form. No imports: also runs under node for tests.
// Accepts (1) JSON, bare or inside ``` fences or surrounded by chatter, in the shape the instructions for
// assistants describe, and (2) ordinary recipe text or markdown with "Ingredients" and "Steps" sections.

const STEP_WORDS = /^(instructions?|steps?|method|directions?|preparation|how to make it)\b/i;
const ING_WORDS = /^ingredients?\b/i;
const NOTE_WORDS = /^(notes?|tips?|variations?|cook'?s notes?)\b/i;
const clean = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const unmark = (s) => clean(s).replace(/^#{1,6}\s*/, '').replace(/^\*\*(.+?)\*\*:?$/, '$1').replace(/^__(.+?)__:?$/, '$1').replace(/:$/, '').trim();

export function toMinutes(v) {
  if (v == null || v === '') return null;
  if (typeof v === 'number') return Math.round(v);
  const s = String(v).toLowerCase();
  let total = 0, hit = false;
  const h = s.match(/(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b/); if (h) { total += parseFloat(h[1]) * 60; hit = true; }
  const m = s.match(/(\d+)\s*(?:m|min|mins|minute|minutes)\b/); if (m) { total += parseInt(m[1], 10); hit = true; }
  if (!hit) { const n = s.match(/^\s*(\d+)\s*$/); if (n) return parseInt(n[1], 10); return null; }
  return Math.round(total);
}

function fromObject(r) {
  const steps = [];
  for (const s of r.instructions || r.steps || r.method || r.directions || []) {
    if (typeof s === 'string') { if (clean(s)) steps.push({ heading: null, text: clean(s).replace(/^\d+[.)]\s*/, '') }); }
    else if (s && Array.isArray(s.steps)) s.steps.forEach((t, i) => { if (clean(t)) steps.push({ heading: i === 0 ? clean(s.heading) || null : null, text: clean(t) }); });
    else if (s && clean(s.text)) steps.push({ heading: clean(s.heading) || null, text: clean(s.text) });
  }
  const ingredients = [];
  for (const i of r.ingredients || []) {
    if (typeof i === 'string') { if (clean(i)) ingredients.push(clean(i)); }
    else if (i && Array.isArray(i.items)) i.items.forEach((x) => { if (clean(x)) ingredients.push(clean(x)); });
    else if (i && clean(i.raw_text || i.text)) ingredients.push(clean(i.raw_text || i.text));
  }
  const tags = (Array.isArray(r.tags) ? r.tags : String(r.tags || '').split(',')).map((t) => clean(typeof t === 'string' ? t : t?.name).toLowerCase()).filter(Boolean);
  const servings = parseInt(r.servings, 10);
  return {
    title: clean(r.title || r.name), description: clean(r.description || r.headnote || r.summary) || '', author: clean(r.author || r.by) || '',
    source_url: clean(r.source_url || r.url) || '', image_source_url: clean(r.image_source_url || r.image_url) || '',
    total_min: toMinutes(r.total_min ?? r.total_time ?? r.time), prep_min: toMinutes(r.prep_min ?? r.prep_time), cook_min: toMinutes(r.cook_min ?? r.cook_time),
    yield_text: clean(r.yield_text || r.yield || (Number.isFinite(servings) ? `${servings} servings` : '')) || '', servings: Number.isFinite(servings) ? servings : null,
    cuisine: clean(r.cuisine) || '', ingredients, instructions: steps, tags: [...new Set(tags)],
  };
}

function fromText(text) {
  const lines = text.replace(/\r/g, '').split('\n').map((l) => l.trim()).filter((l) => l && !/^```/.test(l) && !/^-{3,}$/.test(l));
  if (!lines.length) return null;
  // The title is the first markdown heading or "Title: …" line above the ingredients; failing that, the first
  // line that isn't an assistant's lead-in ("Sure! Here it is:"). Anything before the title is chatter.
  const firstSection = lines.findIndex((l) => { const b = unmark(l); return (ING_WORDS.test(b) || STEP_WORDS.test(b)) && b.length < 30; });
  const head = firstSection < 0 ? lines : lines.slice(0, firstSection);
  let ti = head.findIndex((l) => /^#{1,6}\s+\S/.test(l) || /^(title|recipe)\s*[:\-]\s*\S/i.test(unmark(l)));
  if (ti < 0) ti = head.findIndex((l) => /^\*\*.+\*\*$/.test(l));
  if (ti < 0) ti = head.findIndex((l) => !/[:!]$/.test(l) && !/^(sure|here|okay|ok|certainly|of course)\b/i.test(l));
  if (ti < 0) ti = 0;
  lines.splice(0, ti);
  const out = { title: unmark(lines[0]).replace(/^(title|recipe)\s*[:\-]\s*/i, ''), description: '', author: '', source_url: '', image_source_url: '', total_min: null, prep_min: null,
    cook_min: null, yield_text: '', servings: null, cuisine: '', ingredients: [], instructions: [], tags: [] };
  let section = 'head', heading = null;
  const desc = [];
  for (const raw of lines.slice(1)) {
    const bare = unmark(raw);
    const isHeading = /^#{1,6}\s/.test(raw) || /^\*\*.+\*\*:?$/.test(raw) || /^[A-Za-z' ]{3,40}:$/.test(raw);
    if (ING_WORDS.test(bare) && bare.length < 30) { section = 'ing'; continue; }
    if (STEP_WORDS.test(bare) && bare.length < 30) { section = 'steps'; heading = null; continue; }
    if (NOTE_WORDS.test(bare) && bare.length < 30) { section = 'notes'; continue; }
    if (section === 'head') {
      const kv = bare.match(/^(serves|servings|yield|makes|time|total time|total|prep time|prep|cook time|cook|author|by|source|url|tags|cuisine)\s*[:\-]\s*(.+)$/i);
      if (kv) {
        const k = kv[1].toLowerCase(), v = kv[2].trim();
        if (/serv|yield|makes/.test(k)) { out.yield_text = /^\d+$/.test(v) ? `${v} servings` : v; const n = v.match(/\d+/); if (n) out.servings = parseInt(n[0], 10); }
        else if (/prep/.test(k)) out.prep_min = toMinutes(v);
        else if (/cook/.test(k)) out.cook_min = toMinutes(v);
        else if (/time|total/.test(k)) out.total_min = toMinutes(v);
        else if (/author|by/.test(k)) out.author = v;
        else if (/source|url/.test(k)) out.source_url = (v.match(/https?:\/\/\S+/) || [''])[0] || '';
        else if (/tags/.test(k)) out.tags = v.split(',').map((t) => t.trim().toLowerCase()).filter(Boolean);
        else if (/cuisine/.test(k)) out.cuisine = v;
      } else desc.push(bare);
    } else if (section === 'ing') {
      if (isHeading) continue;                                   // "For the sauce:" group labels are dropped; the list stays flat
      out.ingredients.push(clean(raw.replace(/^[-*•·▢☐]\s*/, '').replace(/^\[\s?\]\s*/, '')));
    } else if (section === 'steps') {
      if (isHeading) { heading = bare; continue; }
      out.instructions.push({ heading, text: clean(raw.replace(/^[-*•]\s*/, '').replace(/^(step\s*)?\d+\s*[.):]\s*/i, '')) }); heading = null;
    } else if (section === 'notes') desc.push(clean(raw.replace(/^[-*•]\s*/, '')));
  }
  out.description = desc.join(' ');
  return out;
}

// Returns {recipe, more} or null. `more` = how many further recipes were in a pasted JSON list (only the first loads).
export function parsePasted(text) {
  const t = String(text || '').trim();
  if (!t) return null;
  const start = t.search(/[[{]/);
  if (start >= 0) {
    for (const end of [t.lastIndexOf('}'), t.lastIndexOf(']')]) {
      if (end <= start) continue;
      try {
        let j = JSON.parse(t.slice(start, end + 1));
        if (j && !Array.isArray(j) && Array.isArray(j.recipes)) j = j.recipes;
        const list = Array.isArray(j) ? j : [j.recipe || j];
        const first = list.find((x) => x && (x.title || x.name));
        if (first) { const recipe = fromObject(first); if (recipe.title && (recipe.ingredients.length || recipe.instructions.length)) return { recipe, more: list.length - 1 }; }
      } catch { /* not JSON at this span: try the next, then plain text */ }
    }
  }
  const recipe = fromText(t);
  return recipe && recipe.title && (recipe.ingredients.length || recipe.instructions.length) ? { recipe, more: 0 } : null;
}
