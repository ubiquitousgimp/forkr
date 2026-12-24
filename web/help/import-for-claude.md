# Importing saved recipes from a website into {{APP}} (instructions for Claude)

You are helping someone move recipes they saved on a recipe website into {{APP}}, a private recipe
app at **https://{{HOST}}**. The job has two halves: collect the links of their saved recipes,
then hand those links to {{APP}}, which fetches and saves each recipe (text, photo, times, tags) itself.

## What you need

- A browser you can drive that is **signed in as this person** to {{HOST}} (with a {{APP}} profile already
  chosen) and, if their saved list is private, to the recipe site. Claude in Chrome is the usual way. If
  either site shows a login page, stop and ask them to sign in; never type credentials yourself.
- Nothing else. There is no API key. {{APP}} sits behind a login, so requests only work from a page on
  `{{HOST}}` in that signed-in browser. `curl`, scripts and other tools will be turned away.

## Half 1: collect the saved-recipe links

Open the site's page of saved recipes (often called a recipe box, favourites or collections) and collect
the address of every recipe on it, one per line. Go through every page of the list and stop at an empty one.

- Many of these pages are drawn by JavaScript, so read the links from the page as shown in the browser,
  not from its raw HTML.
- Compare your count with the number of saved recipes the site shows. A few extra links are harmless;
  far fewer means some pages had not finished loading.
- Only collect links. Do not copy recipe text from the site; {{APP}} reads each recipe from its own page.
- Stay within what the site allows its signed-in members to do, and go slowly: one page at a time.

## Half 2: give the links to {{APP}}

**Simplest (and the person can watch it):** open `https://{{HOST}}/#/add`, press
**🔗 Paste several links**, paste the whole list into the box, press **Import N links**. {{APP}} works
through them one at a time and shows `done of total · added · already had · failed`. Leave the tab open
until it finishes; roughly 2 to 4 seconds per recipe. "Links that didn't import" lists any failures with
the reason.

**Or by script**, from a tab on {{HOST}} (same background pattern):

```js
window.__imp = { done: 0, total: 0, added: 0, exists: 0, failed: [], finished: false };
(async (urls) => {
  window.__imp.total = urls.length;
  for (const url of urls) {
    try {
      const r = await fetch('/api/import/quick', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }) });
      if (r.status === 429) { await new Promise((s) => setTimeout(s, 5000)); urls.push(url); continue; }
      const j = await r.json();
      if (!r.ok) window.__imp.failed.push([url, j.detail || r.status]);
      else if (j.status === 'added') window.__imp.added++;
      else if (j.status === 'exists') window.__imp.exists++;
      else window.__imp.failed.push([url, (j.warnings || []).join('; ')]);
    } catch (e) { window.__imp.failed.push([url, String(e)]); }
    window.__imp.done++;
  }
  window.__imp.finished = true;
})(PASTE_THE_ARRAY_OF_URLS_HERE);
```

`POST /api/import/quick` with `{"url": "...", "tags": ["optional", "extra tags"]}` returns
`{"status": "added" | "exists" | "failed", "recipe_id", "title", "warnings"}`.

Rules for the script route:

- **One request at a time.** The server allows two at once and answers `429` beyond that.
- **It is safe to repeat.** A link already in the library returns `exists` (matched by its address). Re-running a list after an interruption is fine.
- A `401` or a redirect to a login page means the {{APP}} session expired: reload the tab, let the person
  sign in, continue.
- Use only this endpoint and `GET /api/recipes?sort=added` for checking. Do not call anything that
  deletes or edits; if a recipe needs fixing, the person can edit it in the app.

## When it's done

- Open the Library, sort by **Recently added**, and spot-check three or four recipes: photo, ingredients,
  steps.
- Report the totals: added, already had, failed, and the failed links with their reasons. A failed link
  can be retried later or added by hand with **Type it in**.
- Recipes without ingredients or steps are flagged "needs review" in the app.

## Good to know

- This works for links from most recipe sites. A mixed list is fine.
{{#UPSTREAM}}- This {{APP}} can also copy recipes from a linked household: Add → **Browse {{UPSTREAM_NAME}}'s
  recipes**. Many recipes may already be there; copying them or importing them again never creates a
  duplicate.
{{/UPSTREAM}}- New saves later: collect the links again and paste the whole list; only the new ones are added.

---
This page is served by the app at `https://{{HOST}}/help/import-for-claude.md` and linked from Add recipe → "Using Claude?".
