"""Pure ELO maths. The service only persists what this returns."""

import math

MIN_RATING = 100
PROVISIONAL_GAMES = 10
PROVISIONAL_K = 40
ESTABLISHED_K = 20


def k_factor(games_played: int) -> int:
    """New ratings move faster for the first ten games, then settle down."""
    return PROVISIONAL_K if games_played < PROVISIONAL_GAMES else ESTABLISHED_K


def expected(rating: int, opponent: int) -> float:
    return 1.0 / (1.0 + math.pow(10.0, (opponent - rating) / 400.0))


def apply(
    rating_a: int,
    rating_b: int,
    score_a: float,
    *,
    games_a: int = 0,
    games_b: int = 0,
) -> tuple[int, int]:
    """Return the new ratings for a and b. ``score_a`` is 1, 0.5, or 0."""
    chance_a = expected(rating_a, rating_b)
    chance_b = 1.0 - chance_a

    new_a = round(rating_a + k_factor(games_a) * (score_a - chance_a))
    new_b = round(rating_b + k_factor(games_b) * ((1.0 - score_a) - chance_b))
    return max(MIN_RATING, new_a), max(MIN_RATING, new_b)
