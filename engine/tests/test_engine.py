import numpy as np
import pandas as pd
import pytest

from closer import data, features, odds
from closer.ratings import KALMAN_INIT, KalmanRatings


def test_american_decimal_roundtrip():
    for ml in (-500, -110, 100, 150, 900):
        assert np.isclose(odds.decimal_to_american(odds.american_to_decimal(ml)), ml)


@pytest.mark.parametrize("fn", list(odds.DEVIG.values()))
def test_devig_is_probability_and_ordered(fn):
    mh, ma = np.array([-110, -300, 250]), np.array([-110, 250, -300])
    p = fn(mh, ma)
    assert np.all((p > 0) & (p < 1))
    assert np.isclose(p[0], 0.5)
    assert p[1] > 0.5 > p[2]


def test_shin_shades_longshot_more_than_multiplicative():
    mh, ma = np.array([-1000]), np.array([650])
    assert odds.devig_shin(mh, ma)[0] > odds.devig_multiplicative(mh, ma)[0]


@pytest.fixture(scope="module")
def nfl():
    return data.load("NFL")


def test_canonical_table(nfl):
    assert set(data.CANON) <= set(nfl.columns)
    assert nfl.date.is_monotonic_increasing
    played = nfl[nfl.played]
    assert (played.home_win.isin([0, 0.5, 1])).all()


def test_kalman_has_no_lookahead(nfl):
    """Changing a game's result (and every later result) must not change its own
    pre-game prediction or any earlier prediction."""
    g = nfl[nfl.played].reset_index(drop=True)
    base = KalmanRatings(KALMAN_INIT["NFL"]).run(g)
    cut_date = g.date.iloc[len(g) // 2]
    g2 = g.copy()
    later = g2.date >= cut_date
    g2.loc[later, "margin"] = -g2.loc[later, "margin"] + 7
    alt = KalmanRatings(KALMAN_INIT["NFL"]).run(g2)
    upto = g.date <= cut_date
    assert np.allclose(base.k_mu[upto], alt.k_mu[upto])
    assert not np.allclose(base.k_mu[~upto], alt.k_mu[~upto])


def test_team_features_have_no_lookahead(nfl):
    g = nfl[(nfl.season >= 2020)].reset_index(drop=True)
    F = features.build(g, "NFL", KALMAN_INIT["NFL"])
    cut = g.date.iloc[len(g) // 2]
    g2 = g.copy()
    later = g2.date >= cut
    g2.loc[later, "margin"] = 30.0
    g2.loc[later, "home_score"] = g2.loc[later, "away_score"] + 30
    F2 = features.build(g2, "NFL", KALMAN_INIT["NFL"])
    upto = g.date <= cut
    for c in ("form_diff", "k_mu", "rest_diff", "qb_new_home"):
        assert np.allclose(F.loc[upto, c], F2.loc[upto, c]), c
