"""Cross-platform golden values: fail on machines whose float math differs."""
from simulator.config import load_config
from simulator.world import generate_world


GOLDEN_FILL = {
    ("seafood", 45): 0.8115150817487666,
    ("seafood", 64): 0.8179467183694864,
    ("seafood", 67): 0.8066779229110166,
}




def test_fill_fraction_bits_are_platform_independent():
    world = generate_world(1001, load_config(), events=())
    rows = {(r["vendor_id"], r["day_number"]): r for r in world.vendor_daily}
    for key, expected in GOLDEN_FILL.items():
        assert rows[key]["fill_fraction"] == expected, key
