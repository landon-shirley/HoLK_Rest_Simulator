from collections import Counter

import pytest

from simulator import config_hash, generate_world, load_config
from simulator.costs import per_entree_allowance


def test_moors_profile_is_selectable_without_changing_v1():
    before = load_config()
    before_hash = config_hash(before)
    moors = load_config(menu_profile="moors_v2")

    assert before_hash == "4267df9c60c2810b82621deb7856ef53c9742aea3cc287ed663801676ea0ed62"
    assert config_hash(load_config()) == before_hash
    assert config_hash(moors) != before_hash
    assert Counter(item["course"] for item in moors["menu_items"].values()) == {
        "starter": 8, "entree": 16, "side": 6, "dessert": 6,
    }
    assert len(moors["inventory"]["ingredients"]) == 60
    assert set(moors["menu_items"]) == set(moors["inventory"]["recipes"])
    assert per_entree_allowance(moors) == 0
    assert "pan_seared_salmon" not in moors["menu_items"]


def test_moors_profile_recipes_costs_storage_and_vendor_rates():
    moors = load_config(menu_profile="moors_v2")
    ingredients = moors["inventory"]["ingredients"]
    recipes = moors["inventory"]["recipes"]
    vendors = {v["vendor_id"]: v for v in moors["vendors"]}

    assert set(vendors) == {"VND-01", "VND-02", "VND-03", "VND-04"}
    assert all(v["same_day_late_rate"] == 0.05 for v in vendors.values())
    assert all(v["next_day_miss_rate"] == 0.01 for v in vendors.values())
    assert vendors["VND-04"]["delivery_weekdays"] == ["Tuesday", "Friday"]
    assert vendors["VND-04"]["lead_time_days"] == 3
    assert ingredients["ING-54"]["storage_area"] == "dry"
    assert ingredients["ING-55"]["storage_area"] == "dry"
    assert ingredients["ING-16"]["unit_cost"] == pytest.approx(78 / 192)
    assert recipes["DSH-19"]["ING-16"] == pytest.approx(10 / (1 - 0.35))
    for recipe in recipes.values():
        assert recipe and all(key in ingredients and qty > 0 for key, qty in recipe.items())
    assert all(item["vendor_id"] in vendors for item in ingredients.values())


@pytest.mark.parametrize(
    ("ingredient_id", "days", "usable_from_frozen"),
    [("ING-01", 2, False), ("ING-03", 1, False), ("ING-08", 1, False),
     ("ING-07", 0, True), ("ING-09", 0, True)],
)
def test_moors_profile_thaw_rules(ingredient_id, days, usable_from_frozen):
    ingredient = load_config(menu_profile="moors_v2")["inventory"]["ingredients"][ingredient_id]
    assert ingredient["thaw_days"] == days
    assert ingredient["usable_from_frozen"] is usable_from_frozen


def test_moors_regular_menu_food_cost_and_daypart_mixes():
    config = load_config(menu_profile="moors_v2")
    mix = config["sales_mix"]
    recipes = config["inventory"]["recipes"]
    ingredients = config["inventory"]["ingredients"]
    revenue = cost = 0.0
    for daypart, daypart_share in (("lunch", 0.3), ("dinner", 0.7)):
        for course in ("starter", "entree", "side", "dessert"):
            choices = mix[course][daypart]
            assert sum(choices.values()) == pytest.approx(1.0)
            rate = 1.0 if course == "entree" else mix["add_on_rates"][daypart][course]
            for item_id, share in choices.items():
                assert config["menu_items"][item_id]["course"] == course
                weight = daypart_share * rate * share
                revenue += weight * config["menu_items"][item_id]["price"]
                cost += weight * sum(
                    qty * ingredients[ingredient_id]["unit_cost"]
                    for ingredient_id, qty in recipes[item_id].items()
                )
    assert mix["add_on_rates"]["lunch"]["side"] == pytest.approx(0.10)
    assert mix["add_on_rates"]["dinner"]["side"] == pytest.approx(0.25)
    assert cost / revenue == pytest.approx(0.307805492531268, abs=1e-12)
    assert 0.30 <= cost / revenue <= 0.32


def test_moors_substitution_groups_only_reference_matching_courses():
    config = load_config(menu_profile="moors_v2")
    for course, groups in config["substitution"]["groups"].items():
        ids = [item_id for group in groups for item_id in group]
        assert len(ids) == len(set(ids))
        assert all(len(group) >= 2 for group in groups)
        assert all(config["menu_items"][item_id]["course"] == course for item_id in ids)


def test_moors_preview_cannot_run_before_world_mechanics_are_implemented():
    with pytest.raises(NotImplementedError, match="data preview"):
        generate_world(1001, load_config(menu_profile="moors_v2"))


def test_unknown_menu_profile_is_rejected():
    with pytest.raises(ValueError, match="Unknown menu profile"):
        load_config(menu_profile="missing")
