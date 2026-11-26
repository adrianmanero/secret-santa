"""The draw: who gives a gift to whom."""

from __future__ import annotations

import random

from secret_santa.errors import SecretSantaError
from secret_santa.players import Player

MAX_ATTEMPTS = 10_000

Assignments = dict[str, str]
"""Giver name -> receiver name."""


def draw(players: list[Player], seed: int | None = None, max_attempts: int = MAX_ATTEMPTS) -> Assignments:
    """Return a random single cycle (each player gives to the next one, the last to the first).

    A single cycle means nobody gets themselves and there are no closed pairs. Exclusions are
    met by reshuffling; after max_attempts the exclusions are considered impossible.
    """
    rng = random.Random(seed)
    order = list(players)
    for _ in range(max_attempts):
        rng.shuffle(order)
        pairs = list(zip(order, order[1:] + order[:1]))
        if all(receiver.key not in giver.excluded_keys for giver, receiver in pairs):
            return {giver.name: receiver.name for giver, receiver in pairs}
    raise SecretSantaError(
        f'Could not find a valid assignment after {max_attempts} attempts; the exclusions may be impossible'
    )
