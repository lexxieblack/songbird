"""ELO symmetry, floors, and the provisional K window."""

from songbird.games import elo


def test_provisional_k_ends_after_ten_games() -> None:
    assert elo.k_factor(0) == elo.PROVISIONAL_K
    assert elo.k_factor(9) == elo.PROVISIONAL_K
    assert elo.k_factor(10) == elo.ESTABLISHED_K


def test_favourite_gains_less_than_the_underdog() -> None:
    favourite_a, _ = elo.apply(1400, 1000, 1.0, games_a=20, games_b=20)
    underdog_a, _ = elo.apply(1000, 1400, 1.0, games_a=20, games_b=20)

    assert favourite_a - 1400 < underdog_a - 1000


def test_symmetry() -> None:
    a, b = elo.apply(1200, 1300, 1.0, games_a=20, games_b=20)
    mirrored_b, mirrored_a = elo.apply(1300, 1200, 0.0, games_a=20, games_b=20)

    assert (a, b) == (mirrored_a, mirrored_b)


def test_draw_moves_both_towards_each_other() -> None:
    a, b = elo.apply(1200, 1400, 0.5, games_a=20, games_b=20)

    assert a > 1200
    assert b < 1400


def test_ratings_never_drop_below_the_floor() -> None:
    a, b = elo.apply(elo.MIN_RATING, 3000, 0.0, games_a=0, games_b=0)

    assert a == elo.MIN_RATING
    assert b >= elo.MIN_RATING


def test_equal_ratings_provisional_move_is_sized_by_k() -> None:
    a, b = elo.apply(1000, 1000, 1.0, games_a=0, games_b=0)

    assert a == 1020  # 1000 + 40 * (1 - 0.5)
    assert b == 980
