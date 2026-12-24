# Adding a recipe to {{APP}} from a photo (instructions for Claude)

Someone has given you a photo (or several) of a recipe: a cookbook page, a recipe card, a handwritten note,
a screenshot. They want it in their {{APP}}, a private recipe app at **https://{{HOST}}**. You read the photo
and write the recipe out in the format below; {{APP}} does the rest.

## 1. Read the photo carefully

- **Ingredients:** one per line, exactly as printed, amount first: `2 tablespoons olive oil, plus more for
  drizzling`. Keep fractions (`1 1/2 cups`), ranges (`2 to 3 cloves`), sizes (`1 (14-ounce) can`) and
  preparation (`finely chopped`). {{APP}} parses these lines to scale servings and build a grocery list, so
  do not merge two ingredients into one line or split one across two.
- **Steps:** one step per entry, in order, without the numbers. If the recipe has named parts ("For the
  sauce", "To serve"), put the name in `heading` on the first step of that part.
- **Do not invent.** If a quantity, time or temperature is cut off or unreadable, write what is visible, put
  `[unclear]` where the gap is, and tell the person which lines to check against the page.
- **Handwritten notes and margin scribbles** ("use half the sugar", "great with rice") are not part of the
  recipe text. Keep them aside; see step 4.
- **Headnote:** summarise the introduction in a sentence or two in your own words for `description`.
  Ingredients and steps should be faithful; the story around them does not need to be copied.
- Times in minutes. `servings` is a whole number (if the page says "serves 4 to 6", use 4 and put
  `"4 to 6 servings"` in `yield_text`). Tags are short and lowercase: the course, the main ingredient,
  the source (`cookbook`, the book's title, `family`).
- Two recipes on one page are two separate blocks.

## 2. Write it in this format

```json
{
  "title": "Braised Leeks with Mustard Dressing",
  "description": "Soft oven-braised leeks under a sharp dressing; good warm or cold.",
  "author": "Name of the cook or book",
  "servings": 4,
  "yield_text": "4 servings",
  "prep_min": 15,
  "cook_min": 35,
  "total_min": 50,
  "cuisine": "french",
  "tags": ["side dish", "vegetarian", "cookbook"],
  "ingredients": [
    "4 medium leeks, trimmed and halved lengthwise",
    "2 tablespoons olive oil",
    "1 teaspoon Dijon mustard"
  ],
  "instructions": [
    { "heading": null, "text": "Heat the oven to 400 degrees." },
    { "heading": null, "text": "Lay the leeks in a baking dish, add the oil and 1/2 cup water, cover and bake 30 minutes." },
    { "heading": "Dressing", "text": "Whisk the mustard with the pan juices and spoon over the leeks." }
  ],
  "source_url": ""
}
```

Leave out any field you do not know (or use `null`); only `title`, `ingredients` and `instructions` matter.
Plain text with a title line, an "Ingredients" section and a "Steps" section is also understood, but the
JSON above is more reliable.

## 3. Get it into {{APP}}

**If the person is doing the pasting (works from any Claude, including the phone app):** give them the JSON
block and tell them: open {{APP}} → **＋ Add** → **📋 Paste a recipe**, paste, press **Fill in the form**.
They check it against the page, attach a photo with "…or upload / take a photo", and press **Save recipe**.
One recipe per paste.

**If you are driving their browser (for example Claude in Chrome), signed in to {{APP}} as them:** save it
yourself from a tab on `{{HOST}}`. There is no API key; requests only work from a page on that site.

```js
const recipe = { /* the object from step 2 */ };
const res = await fetch('/api/import/confirm', {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ recipe }),
});
const saved = await res.json();        // { recipe: { id, title, … }, warnings: [] }
```

`ingredients` must be a list of strings, `instructions` a list of `{heading, text}`, `tags` a list of
strings. A `401` or a login page means the session expired: reload and let the person sign in.

Then open `https://{{HOST}}/#/recipe/<id>` and read it back to the person so they can compare it with the
page before you move to the next one.

## 4. The photo and the notes

- **Dish photo.** A recipe looks much better with one. Best to worst: a photo of the finished dish the
  person took; the picture of the dish cropped out of the page photo (crop generously; a little page edge is
  fine); the whole page photo; none. To attach it in the browser: open `https://{{HOST}}/#/add/<id>`
  (the edit screen), put the image file into the "…or upload / take a photo" field, press **Save changes**.
  If the image is already on the web, set `"image_source_url"` in the recipe instead and {{APP}} downloads it.
- **Their own notes.** Add each margin note as a note on the recipe page (the Notes box at the bottom), or
  from the browser: `POST /api/recipes/<id>/notes` with `{"body": "used half the sugar"}`.
- **Sides the recipe assumes** (rice, bread) can go under "Also buy" on the recipe page so they reach the
  grocery list.

## 5. Finish

Tell the person what you added, what you marked `[unclear]`, and anything on the page you left out. If they
gave you a stack of pages, do them one at a time and keep a short list of what was done.

Stay within adding recipes, photos and notes. Do not edit or delete other recipes.
