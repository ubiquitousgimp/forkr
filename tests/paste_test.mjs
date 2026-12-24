// node tests/paste_test.mjs  — checks the Add page's "Paste a recipe" parser.
import assert from 'node:assert/strict';
import { parsePasted, toMinutes } from '../web/js/paste.js';

assert.equal(toMinutes('1 h 30 min'), 90); assert.equal(toMinutes('45 minutes'), 45); assert.equal(toMinutes(20), 20); assert.equal(toMinutes('2 hours'), 120); assert.equal(toMinutes('soon'), null);

const json = parsePasted('Here is the recipe:\n```json\n' + JSON.stringify({ title: 'Braised Leeks', servings: 4, total_time: '50 min', tags: ['Side Dish', 'cookbook'],
  ingredients: ['4 leeks, trimmed', { heading: 'Dressing', items: ['2 tbsp olive oil', '1 tsp mustard'] }],
  instructions: ['1. Heat the oven.', { heading: 'Dressing', text: 'Whisk everything.' }] }) + '\n```\nEnjoy!');
assert.equal(json.recipe.title, 'Braised Leeks'); assert.equal(json.recipe.servings, 4); assert.equal(json.recipe.total_min, 50);
assert.deepEqual(json.recipe.ingredients, ['4 leeks, trimmed', '2 tbsp olive oil', '1 tsp mustard']);
assert.deepEqual(json.recipe.instructions, [{ heading: null, text: 'Heat the oven.' }, { heading: 'Dressing', text: 'Whisk everything.' }]);
assert.deepEqual(json.recipe.tags, ['side dish', 'cookbook']); assert.equal(json.recipe.yield_text, '4 servings');

const list = parsePasted(JSON.stringify([{ title: 'A', ingredients: ['1 egg'], steps: ['Fry.'] }, { title: 'B', ingredients: ['x'] }]));
assert.equal(list.recipe.title, 'A'); assert.equal(list.more, 1);
assert.equal(parsePasted(JSON.stringify({ recipe: { name: 'Wrapped', ingredients: ['1 egg'] } })).recipe.title, 'Wrapped');

const md = parsePasted(`# Grandma's Corn Pudding
Serves: 6
Time: 1 hour 10 minutes
By: Grandma June
A soft, custardy side for holidays.

## Ingredients
- 2 cups corn kernels
* 3 eggs
For the topping:
- 2 tbsp butter

## Instructions
1. Heat oven to 350.
2) Mix everything.
**Topping**
3. Dot with butter and bake.

Notes
- Doubles well.`);
assert.equal(md.recipe.title, "Grandma's Corn Pudding"); assert.equal(md.recipe.servings, 6); assert.equal(md.recipe.total_min, 70); assert.equal(md.recipe.author, 'Grandma June');
assert.deepEqual(md.recipe.ingredients, ['2 cups corn kernels', '3 eggs', '2 tbsp butter']);
assert.deepEqual(md.recipe.instructions, [{ heading: null, text: 'Heat oven to 350.' }, { heading: null, text: 'Mix everything.' }, { heading: 'Topping', text: 'Dot with butter and bake.' }]);
assert.match(md.recipe.description, /custardy side/); assert.match(md.recipe.description, /Doubles well/);

assert.equal(parsePasted('just some chatter with no recipe in it'), null); assert.equal(parsePasted(''), null); assert.equal(parsePasted('{"broken": '), null);
const chatty = parsePasted("Sure! Here it is:\n\n# Weeknight Dal\nServes: 4\nA quick dal.\n\n## Ingredients\n- 1 cup red lentils\n\n## Steps\n1. Simmer.\n\nLet me know if you want changes!");
assert.equal(chatty.recipe.title, 'Weeknight Dal'); assert.equal(chatty.recipe.yield_text, '4 servings'); assert.equal(chatty.recipe.description, 'A quick dal.');
const plain = parsePasted("Here's the recipe from the card:\nAunt Bea's Biscuits\nIngredients\n2 cups flour\n1 tbsp baking powder\nDirections\nMix. Bake at 425.");
assert.equal(plain.recipe.title, "Aunt Bea's Biscuits"); assert.deepEqual(plain.recipe.ingredients, ['2 cups flour', '1 tbsp baking powder']);
const bold = parsePasted("**Tomato Soup**\n\n**Ingredients**\n- 2 lb tomatoes\n\n**Method**\n1. Roast.\n2. Blend.");
assert.equal(bold.recipe.title, 'Tomato Soup'); assert.equal(bold.recipe.instructions.length, 2);
console.log('paste parser ok');
