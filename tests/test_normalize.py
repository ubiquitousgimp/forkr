from app.services.normalize import (first_image_url, flatten_instructions, normalize_fractions, normalize_jsonld,
                                    parse_duration_minutes, parse_servings, split_list)


def test_image_shapes():
    assert first_image_url([{"@type": "ImageObject", "contentUrl": "a.jpg"}, {"contentUrl": "b.jpg"}]) == "a.jpg"
    assert first_image_url({"@type": "ImageObject", "url": "c.jpg"}) == "c.jpg"
    assert first_image_url("d.jpg") == "d.jpg"
    assert first_image_url(["e.jpg"]) == "e.jpg"
    assert first_image_url(None) is None
    assert first_image_url([]) is None


def test_instructions_section_and_strings():
    steps = flatten_instructions({"@type": "HowToSection", "name": "Make the dough", "itemListElement": [
        {"@type": "HowToStep", "text": "Mix."}, {"@type": "HowToStep", "text": "Knead."}]})
    assert steps == [{"heading": "Make the dough", "text": "Mix."}, {"heading": None, "text": "Knead."}]
    assert flatten_instructions(["Step one", "Step <b>two</b>"]) == [{"heading": None, "text": "Step one"}, {"heading": None, "text": "Step two"}]
    assert flatten_instructions(None) == []
    assert flatten_instructions("Just one paragraph.") == [{"heading": None, "text": "Just one paragraph."}]


def test_durations():
    assert parse_duration_minutes("PT0H40M") == 40
    assert parse_duration_minutes("PT1H30M") == 90
    assert parse_duration_minutes("P1DT2H") == 1560
    assert parse_duration_minutes(None) is None
    assert parse_duration_minutes("garbage") is None


def test_servings_and_lists():
    assert parse_servings("4 to 6 servings") == 4
    assert parse_servings("12 pancakes (4 to 6 servings)") == 4
    assert parse_servings("1 drink") == 1
    assert parse_servings("") is None
    assert split_list("main course, Dinner ,weeknight") == ["main course", "dinner", "weeknight"]
    assert split_list(["A", "b, c"]) == ["a", "b", "c"]


def test_fractions():
    assert normalize_fractions("1½ cups") == "1 1/2 cups"
    assert normalize_fractions("¾ cup") == "3/4 cup"


def test_full_normalise_minimal():
    d = normalize_jsonld({"@type": "Recipe", "name": "X", "recipeIngredient": ["1 egg "], "recipeInstructions": [{"@type": "HowToStep", "text": "Cook"}],
                          "recipeYield": "2 servings", "aggregateRating": {"ratingValue": "4.5", "ratingCount": 10},
                          "recipeCategory": "dinner, easy", "keywords": "easy, eggs", "author": {"name": "A"}},
                         source_url="https://cooking.nytimes.com/recipes/1-x")
    assert d["title"] == "X" and d["servings"] == 2 and d["rating"] == 4.5 and d["rating_count"] == 10
    assert d["ingredients"] == ["1 egg"] and d["source_site"] == "cooking.nytimes.com" and d["author"] == "A"
    assert d["tags"] == [("dinner", "category"), ("easy", "category"), ("eggs", "keyword")]
    assert d["needs_review"] is False
    assert normalize_jsonld({"name": "Empty"})["needs_review"] is True


def test_clean_steps_and_double_entities():
    from app.services.normalize import clean_steps, clean_text
    assert clean_text("cut into 12 pieces&amp;mdash;2 drumsticks at 400&amp;#176;F") == "cut into 12 pieces—2 drumsticks at 400°F"
    steps = clean_steps([{"heading": None, "text": "Whisk everything together and chill for 1 hour."}, {"heading": None, "text": "Williams-Sonoma Test Kitchen"}, {"heading": None, "text": "Serves 4."}, {"heading": None, "text": "Lori Rice"}, {"heading": None, "text": "Serve warm"}, {"heading": None, "text": "Enjoy!"}])
    assert [s["text"] for s in steps] == ["Whisk everything together and chill for 1 hour.", "Serve warm", "Enjoy!"]
