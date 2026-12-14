"""Pre-game feature matrix. Every feature is computed from games strictly before
the one being predicted (team-level values are shifted by one game)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import odds
from .ratings import ELO_DEFAULTS, KalmanParams, KalmanRatings, run_elo

REST_CAP = {"NFL": 14, "NBA": 5}

FUNDAMENTAL = ["k_mu", "k_sd", "k_z", "elo_diff", "rest_diff", "rest_home", "rest_away",
               "form_diff", "neutral", "playoff"]
NBA_ONLY = ["b2b_home", "b2b_away", "games_in_5_home", "games_in_5_away"]
NFL_ONLY = ["qb_new_home", "qb_new_away", "qb_exp_home", "qb_exp_away", "short_week_home", "short_week_away"]
MARKET = ["p_mkt", "spread_home", "total", "overround"]


def feature_cols(sport: str, market: bool) -> list[str]:
    cols = FUNDAMENTAL + (NBA_ONLY if sport == "NBA" else NFL_ONLY)
    return cols + (MARKET if market else [])


def _team_long(g: pd.DataFrame) -> pd.DataFrame:
    home = pd.DataFrame({"gi": g.index, "team": g.home, "is_home": 1, "date": g.date, "season": g.season,
                         "resid": g.margin - g.k_mu, "qb": g.home_qb, "played": g.played})
    away = pd.DataFrame({"gi": g.index, "team": g.away, "is_home": 0, "date": g.date, "season": g.season,
                         "resid": -(g.margin - g.k_mu), "qb": g.away_qb, "played": g.played})
    return pd.concat([home, away]).sort_values(["team", "date", "is_home"]).reset_index(drop=True)


def build(g: pd.DataFrame, sport: str, kalman: KalmanParams) -> pd.DataFrame:
    g = g.copy()
    g = g.join(KalmanRatings(kalman).run(g))
    g = g.join(run_elo(g, ELO_DEFAULTS[sport]))
    g["k_z"] = g.k_mu / g.k_pred_sd

    L = _team_long(g)
    grp = L.groupby("team", sort=False)
    prev_date = grp.date.shift(1)
    cap = REST_CAP[sport]
    L["rest"] = ((L.date - prev_date).dt.days).clip(upper=cap).fillna(cap)
    # Form: exponentially weighted residual vs the rating model, prior games only.
    L["form"] = grp.resid.transform(lambda s: s.shift(1).ewm(halflife=4, min_periods=1).mean()).fillna(0.0)
    if sport == "NBA":
        L["b2b"] = (L.rest <= 1).astype(int)
        # Games played in the previous 5 days (schedule density), excluding today.
        dn = L.date.values.astype("datetime64[D]").astype(np.int64)
        g5 = np.zeros(len(L), dtype=int)
        for _, ix in grp.indices.items():
            d = dn[ix]
            g5[ix] = np.searchsorted(d, d, side="left") - np.searchsorted(d, d - 5, side="left")
        L["games_in_5"] = g5
    else:
        prev_qb = grp.qb.shift(1)
        L["qb_new"] = ((L.qb != prev_qb) & prev_qb.notna() & L.qb.notna()).astype(int)
        # Prior starts by this QB for this team, capped at 34 (two seasons).
        L["qb_exp"] = L.groupby(["team", "qb"], dropna=False).cumcount().clip(upper=34)
        L.loc[L.qb.isna(), "qb_exp"] = 8
        L["short_week"] = (L.rest <= 5).astype(int)

    keep = ["rest", "form"] + (["b2b", "games_in_5"] if sport == "NBA" else ["qb_new", "qb_exp", "short_week"])
    for side, flag in (("home", 1), ("away", 0)):
        part = L[L.is_home == flag].set_index("gi")[keep]
        part.columns = [f"{c}_{side}" for c in keep]
        g = g.join(part)
    g["rest_diff"] = g.rest_home - g.rest_away
    g["form_diff"] = g.form_home - g.form_away

    have = g.ml_home.notna() & g.ml_away.notna()
    g["p_mkt"] = np.nan
    g.loc[have, "p_mkt"] = odds.devig_shin(g.loc[have, "ml_home"], g.loc[have, "ml_away"])
    if "p_consensus" in g:
        # Live rows: the market view is the median no-vig price across books,
        # while ml_home / ml_away hold the best available price for EV.
        g["p_mkt"] = g.p_consensus.where(g.p_consensus.notna(), g.p_mkt)
    g["overround"] = np.nan
    g.loc[have, "overround"] = odds.overround(g.loc[have, "ml_home"], g.loc[have, "ml_away"])
    return g
