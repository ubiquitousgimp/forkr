import os
import pathlib
import tempfile

import pytest

tmp = tempfile.mkdtemp()
os.environ["FORKR_DATA"] = tmp

from app import config, db  # noqa: E402
from app.services import recipes, swipes  # noqa: E402

config.DATA_DIR = pathlib.Path(tmp); config.DB_PATH = config.DATA_DIR / "t.db"; config.IMAGES_DIR = config.DATA_DIR / "images"


@pytest.fixture
def conn():
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    c = db.connect(); db.migrate(c); db.seed_users(c)
    for i in range(6):
        recipes.insert_recipe(c, {"title": f"R{i}", "ingredients": ["1 egg"], "instructions": [{"heading": None, "text": "cook"}], "rating": 5 - i * 0.5, "tags": [("dinner", "category")]}, parse_ingredients=False)
    return c


def test_match_requires_both(conn):
    m, cz = swipes.household_ids(conn)
    assert swipes.swipe(conn, m, 1, "like") == {"matched": False, "new_match": False}
    assert swipes.matches(conn, cz) == []
    assert [r["id"] for r in swipes.pending(conn, cz)] == [1]
    res = swipes.swipe(conn, cz, 1, "super")
    assert res["matched"] and res["new_match"]
    assert [r["id"] for r in swipes.matches(conn, m)] == [1]
    assert swipes.pending(conn, cz) == []
    # re-liking an existing match is not a *new* match
    assert swipes.swipe(conn, cz, 1, "like") == {"matched": True, "new_match": False}
    # a pass breaks it
    assert swipes.swipe(conn, cz, 1, "pass")["matched"] is False
    assert swipes.matches(conn, m) == []


def test_deck_excludes_swiped_and_prioritises_partner(conn):
    m, cz = swipes.household_ids(conn)
    swipes.swipe(conn, m, 4, "like")   # partner likes the lowest-rated recipe
    swipes.swipe(conn, cz, 2, "pass")
    swipes.swipe(conn, cz, 3, "like")
    d = swipes.deck(conn, cz, limit=10)
    ids = [r["id"] for r in d]
    assert 2 not in ids and 3 not in ids
    assert ids[0] == 4 and d[0]["partner_liked"] is True
    assert swipes.deck_remaining(conn, cz) == 4


def test_undo(conn):
    m, _ = swipes.household_ids(conn)
    swipes.swipe(conn, m, 5, "pass")
    assert swipes.mine(conn, m, 5)["direction"] == "pass"
    u = swipes.undo_last(conn, m)
    assert u["direction"] == "pass" and u["recipe"]["id"] == 5
    assert swipes.mine(conn, m, 5) is None
    assert swipes.undo_last(conn, m) is None


def test_unswipe_returns_recipe_to_pending(conn):
    swipes.swipe(conn, 2, 1, "like")            # the partner likes it
    assert [r["id"] for r in swipes.pending(conn, 1)] == [1]
    assert swipes.swipe(conn, 1, 1, "like")["new_match"]  # we like it: match
    assert swipes.pending(conn, 1) == []
    res = swipes.unswipe(conn, 1, 1)            # we un-like
    assert res == {"removed": True, "match_ended": True}
    assert [r["id"] for r in swipes.pending(conn, 1)] == [1]   # back under "their likes"
    assert swipes.mine(conn, 1, 1) is None
    assert 1 in [c["id"] for c in swipes.deck(conn, 1, limit=50)]  # and back in the deck
    assert swipes.unswipe(conn, 1, 1)["removed"] is False
