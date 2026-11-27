"""Named, reproducible random-number streams."""

import hashlib

import numpy as np


def make_rng(master_seed: int, subsystem_name: str) -> np.random.Generator:
    if not subsystem_name:
        raise ValueError("subsystem_name must not be empty")
    seed_material = f"{master_seed}:{subsystem_name}".encode("utf-8")
    digest = hashlib.sha256(seed_material).digest()
    seed_words = np.frombuffer(digest, dtype=">u4").astype(np.uint32).tolist()
    return np.random.default_rng(np.random.SeedSequence(seed_words))
