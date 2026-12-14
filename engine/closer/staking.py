"""Bet selection and sizing."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .odds import american_to_decimal


@dataclass
class StakePolicy:
    min_ev: float = 0.02          # require 2% expected value per unit after vig
    kelly_mult: float = 0.25      # quarter Kelly: ~44% of full Kelly growth at 1/4 the volatility,
                                  # and far more forgiving when p is overstated
    max_frac: float = 0.03        # never more than 3% of bankroll on one game
    max_day_frac: float = 0.15    # cap total exposure per date
    price_band: tuple = (-500, 500)  # skip extreme favorites and longshots, where models are weakest
    sd_shrink: float = 1.0        # shrink edge by model uncertainty (in prob units)


def choose_side(p_home, ml_home, ml_away, policy: StakePolicy, p_sd=None):
    """Return side (+1 home, -1 away, 0 none), price taken, model p for that side, EV."""
    p_home = np.asarray(p_home, float)
    dh, da = american_to_decimal(ml_home), american_to_decimal(ml_away)
    ev_h, ev_a = p_home * dh - 1, (1 - p_home) * da - 1
    if p_sd is not None:
        # Penalize EV by uncertainty: bet on a lower-confidence-bound probability.
        ev_h = (p_home - policy.sd_shrink * p_sd) * dh - 1
        ev_a = ((1 - p_home) - policy.sd_shrink * p_sd) * da - 1
    lo, hi = policy.price_band
    ok_h = (np.asarray(ml_home) >= lo) & (np.asarray(ml_home) <= hi)
    ok_a = (np.asarray(ml_away) >= lo) & (np.asarray(ml_away) <= hi)
    ev_h = np.where(ok_h, ev_h, -np.inf)
    ev_a = np.where(ok_a, ev_a, -np.inf)
    side = np.where((ev_h >= ev_a) & (ev_h > policy.min_ev), 1, np.where(ev_a > policy.min_ev, -1, 0))
    price = np.where(side == 1, ml_home, np.where(side == -1, ml_away, np.nan))
    p_side = np.where(side == 1, p_home, 1 - p_home)
    ev = np.where(side == 1, ev_h, np.where(side == -1, ev_a, 0.0))
    return side, price, p_side, ev


def kelly_stake(p_side, price, policy: StakePolicy):
    b = american_to_decimal(price) - 1
    f = np.clip((p_side * (b + 1) - 1) / b, 0, None)
    return np.minimum(policy.kelly_mult * f, policy.max_frac)


def simulate(df: pd.DataFrame, p_col: str, policy: StakePolicy, seed: int = 0) -> dict:
    """Flat-unit and Kelly bankroll simulation over a test set (sorted by date)."""
    d = df.sort_values("date")
    side, price, p_side, ev = choose_side(d[p_col].to_numpy(), d.ml_home.to_numpy(), d.ml_away.to_numpy(), policy)
    bet = side != 0
    y = d.home_win.to_numpy()
    won = np.where(side == 1, y == 1, y == 0)
    push = y == 0.5
    dec = american_to_decimal(np.where(bet, price, 100))
    unit_pnl = np.where(push, 0.0, np.where(won, dec - 1, -1.0))[bet]
    n = int(bet.sum())
    res = {"bets": n, "share_of_games": n / max(len(d), 1)}
    if n == 0:
        return res | {"roi": 0.0, "roi_lo": 0.0, "roi_hi": 0.0, "units": 0.0, "kelly_final": 1.0, "max_drawdown": 0.0,
                      "hit_rate": 0.0, "avg_ev": 0.0, "curve": []}
    rng = np.random.default_rng(seed)
    boots = unit_pnl[rng.integers(0, n, size=(2000, n))].mean(axis=1)

    # Kelly with simultaneous same-day bets sized off the start-of-day bankroll.
    frac = kelly_stake(p_side, np.where(bet, price, 100), policy) * bet
    bank, peak, mdd, curve = 1.0, 1.0, 0.0, []
    dates = d.date.to_numpy()
    pnl_frac = np.where(push, 0.0, np.where(won, dec - 1, -1.0))
    for day, ix in pd.Series(np.arange(len(d))).groupby(dates).indices.items():
        f = frac[ix]
        tot = f.sum()
        if tot > policy.max_day_frac:
            f = f * policy.max_day_frac / tot
        bank *= 1 + (f * pnl_frac[ix]).sum()
        peak = max(peak, bank)
        mdd = max(mdd, 1 - bank / peak)
        curve.append((pd.Timestamp(day).strftime("%Y-%m-%d"), round(bank, 4)))
    return res | {
        "roi": float(unit_pnl.mean()), "roi_lo": float(np.quantile(boots, 0.025)), "roi_hi": float(np.quantile(boots, 0.975)),
        "units": float(unit_pnl.sum()), "hit_rate": float(won[bet].mean()), "avg_ev": float(ev[bet].mean()),
        "avg_price": float(np.median(price[bet])), "kelly_final": float(bank), "max_drawdown": float(mdd), "curve": curve,
    }
