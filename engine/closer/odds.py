"""Odds math: conversions and vig removal, vectorized over numpy arrays."""
from __future__ import annotations

import numpy as np


def american_to_decimal(ml):
    ml = np.asarray(ml, dtype=float)
    return np.where(ml > 0, 1 + ml / 100.0, 1 + 100.0 / np.abs(ml))


def decimal_to_american(d):
    d = np.asarray(d, dtype=float)
    return np.where(d >= 2, (d - 1) * 100.0, -100.0 / (d - 1))


def prob_to_american(p):
    """Fair (no-vig) American price for probability p."""
    return decimal_to_american(1.0 / np.asarray(p, dtype=float))


def implied(ml):
    """Raw implied probability (includes vig)."""
    return 1.0 / american_to_decimal(ml)


def overround(ml_home, ml_away):
    return implied(ml_home) + implied(ml_away) - 1.0


def devig_multiplicative(ml_home, ml_away):
    qh, qa = implied(ml_home), implied(ml_away)
    return qh / (qh + qa)


def devig_power(ml_home, ml_away, iters: int = 60):
    """Find k with qh^k + qa^k = 1. Shades longshots more than favorites."""
    qh, qa = implied(ml_home), implied(ml_away)
    lo, hi = np.ones_like(qh), np.full_like(qh, 3.0)
    for _ in range(iters):
        k = (lo + hi) / 2
        s = qh ** k + qa ** k
        lo = np.where(s > 1, k, lo)
        hi = np.where(s > 1, hi, k)
    k = (lo + hi) / 2
    return qh ** k / (qh ** k + qa ** k)


def devig_shin(ml_home, ml_away, iters: int = 60):
    """Shin (1993) model: vig as protection against insider money.

    Solves for z (share of insider volume) by bisection, vectorized.
    Best-calibrated of the three on sports moneylines in most studies,
    because it handles the favorite-longshot bias.
    """
    q = np.stack([implied(ml_home), implied(ml_away)])
    Q = q.sum(axis=0)

    def probs(z):
        return (np.sqrt(z ** 2 + 4 * (1 - z) * q ** 2 / Q) - z) / (2 * (1 - z))

    lo, hi = np.zeros_like(Q), np.full_like(Q, 0.4)
    for _ in range(iters):
        z = (lo + hi) / 2
        s = probs(z).sum(axis=0)
        lo = np.where(s > 1, z, lo)
        hi = np.where(s > 1, hi, z)
    p = probs((lo + hi) / 2)
    return p[0] / p.sum(axis=0)


DEVIG = {"multiplicative": devig_multiplicative, "power": devig_power, "shin": devig_shin}


def ev_per_unit(p, ml):
    """Expected profit per 1 unit staked at American price ml with win prob p."""
    return np.asarray(p) * american_to_decimal(ml) - 1.0


def kelly_fraction(p, ml):
    """Full-Kelly fraction of bankroll for a binary bet."""
    b = american_to_decimal(ml) - 1.0
    return np.clip((np.asarray(p) * (b + 1) - 1) / b, 0, None)
