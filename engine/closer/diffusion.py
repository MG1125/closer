"""Spread + total -> moneyline, priced as a random walk with key-number fields.

Scoring is close to a biased random walk (Gabel & Redner 2012), so the final
margin M is roughly Gaussian around the market's expected margin, and its width
grows with the number of scoring events, which the total proxies. Real margins
also pile up on key numbers (3 and 7 in the NFL) because of how points come in
chunks. Both effects fit in one Gibbs distribution over integer margins:

    P(M = m) ∝ exp( -(m - mu)^2 / (2 sigma^2) + h_|m| )
    sigma    = sigma0 * (total / T_ref) ** gamma

h_k is a local "field" that raises or lowers the weight of margin k. A pure
random walk with Poisson scoring predicts gamma = 1/2 (variance proportional to
the number of scores); the fit tests that.

mu is not taken as the spread itself. It is solved per game so that the spread
bet is fair at its de-vigged cover probability, which uses the spread juice
when the data has it (NFL) and 50/50 otherwise. P(home win) then follows from
the same distribution, with ties treated as pushes.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import logsumexp

from .odds import devig_multiplicative

KEYS = {"NFL": [0, 1, 2, 3, 4, 6, 7, 8, 10, 14], "NBA": [0, 1, 2, 3]}
HALF_WIDTH = {"NFL": 60, "NBA": 70}
T_REF = {"NFL": 44.0, "NBA": 215.0}
TOTAL_OK = {"NFL": (25.0, 70.0), "NBA": (160.0, 270.0)}
SIGMA_INIT = {"NFL": 13.5, "NBA": 12.0}


@dataclass
class DiffusionParams:
    sigma0: float
    gamma: float
    fields: dict = field(default_factory=dict)   # key number -> h


class SpreadDiffusion:
    def __init__(self, sport: str, l2: float = 1e-3):
        self.sport = sport
        self.keys = KEYS[sport]
        self.m = np.arange(-HALF_WIDTH[sport], HALF_WIDTH[sport] + 1, dtype=float)
        self.absm = np.abs(self.m).astype(int)
        self.key_idx = [np.where(self.absm == k)[0] for k in self.keys]
        self.l2 = l2
        self.params: DiffusionParams | None = None

    # -------------------------------------------------------------- inputs
    def _totals(self, df: pd.DataFrame) -> np.ndarray:
        lo, hi = TOTAL_OK[self.sport]
        t = df.total.to_numpy(dtype=float)
        t = np.where((t >= lo) & (t <= hi), t, np.nan)
        fill = getattr(self, "_total_fill", T_REF[self.sport])
        return np.where(np.isnan(t), fill, t)

    def _cover_target(self, df: pd.DataFrame) -> np.ndarray:
        """De-vigged probability that home covers, from the spread juice when available."""
        if "spread_odds_home" not in df:
            return np.full(len(df), 0.5)
        h = df.spread_odds_home.to_numpy(dtype=float)
        a = df.spread_odds_away.to_numpy(dtype=float)
        ok = np.isfinite(h) & np.isfinite(a) & (np.abs(h) >= 100) & (np.abs(a) >= 100)
        c = np.full(len(df), 0.5)
        if ok.any():
            c[ok] = devig_multiplicative(h[ok], a[ok])
        return np.clip(c, 0.3, 0.7)

    # -------------------------------------------------------- distribution
    def _field_vec(self, h: np.ndarray) -> np.ndarray:
        f = np.zeros_like(self.m)
        for idx, val in zip(self.key_idx, h):
            f[idx] = val
        return f

    def _logits(self, mu, sigma, fvec):
        return -((self.m[None, :] - mu[:, None]) ** 2) / (2 * sigma[:, None] ** 2) + fvec[None, :]

    def _probs(self, mu, sigma, fvec):
        z = self._logits(mu, sigma, fvec)
        z -= z.max(axis=1, keepdims=True)
        p = np.exp(z)
        return p / p.sum(axis=1, keepdims=True)

    def _solve_mu(self, s, c, sigma, fvec, iters=32):
        """Find mu so that P(M > s) / (P(M > s) + P(M < s)) = c, by vectorized bisection."""
        lo, hi = s - 12.0, s + 12.0
        above = self.m[None, :] > s[:, None]
        below = self.m[None, :] < s[:, None]
        for _ in range(iters):
            mid = (lo + hi) / 2
            P = self._probs(mid, sigma, fvec)
            pa, pb = (P * above).sum(1), (P * below).sum(1)
            cov = pa / np.maximum(pa + pb, 1e-12)
            lo = np.where(cov < c, mid, lo)
            hi = np.where(cov < c, hi, mid)
        return (lo + hi) / 2

    # ----------------------------------------------------------------- fit
    def _unpack(self, x):
        return float(np.exp(x[0])), float(x[1]), np.asarray(x[2:])

    def _nll_and_grad(self, x, mu, logT, y_idx):
        sigma0, gamma, h = self._unpack(x)
        sigma = sigma0 * np.exp(gamma * logT)
        fvec = self._field_vec(h)
        z = self._logits(mu, sigma, fvec)
        lse = logsumexp(z, axis=1)
        n = len(mu)
        rows = np.arange(n)
        nll = (lse - z[rows, y_idx]).mean() + self.l2 * (h ** 2).sum()

        P = np.exp(z - lse[:, None])
        d2 = (self.m[None, :] - mu[:, None]) ** 2 / sigma[:, None] ** 2     # d logit / d log sigma
        g_logsig = (P * d2).sum(1) - d2[rows, y_idx]                          # d nll_i / d log sigma_i
        grad = np.empty_like(x)
        grad[0] = g_logsig.mean()
        grad[1] = (g_logsig * logT).mean()
        for j, idx in enumerate(self.key_idx):
            grad[2 + j] = P[:, idx].sum(1).mean() - np.isin(y_idx, idx).mean() + 2 * self.l2 * h[j]
        return nll, grad

    def fit(self, df: pd.DataFrame, rounds: int = 2) -> "SpreadDiffusion":
        d = df[df.spread_home.notna() & df.margin.notna()]
        lo, hi = TOTAL_OK[self.sport]
        good = d.total.between(lo, hi)
        self._total_fill = float(d.loc[good, "total"].median()) if good.any() else T_REF[self.sport]
        T = self._totals(d)
        logT = np.log(T / T_REF[self.sport])
        s = d.spread_home.to_numpy(dtype=float)
        c = self._cover_target(d)
        y = np.clip(d.margin.to_numpy(dtype=float), self.m[0], self.m[-1])
        y_idx = (y - self.m[0]).astype(int)

        x = np.r_[np.log(SIGMA_INIT[self.sport]), 0.5, np.zeros(len(self.keys))]
        bounds = [(np.log(5), np.log(25)), (-0.5, 2.0)] + [(-8.0, 4.0)] * len(self.keys)
        mu = s.copy()
        for _ in range(rounds):
            res = minimize(self._nll_and_grad, x, args=(mu, logT, y_idx), jac=True, method="L-BFGS-B", bounds=bounds)
            x = res.x
            sigma0, gamma, h = self._unpack(x)
            mu = self._solve_mu(s, c, sigma0 * np.exp(gamma * logT), self._field_vec(h))
        sigma0, gamma, h = self._unpack(x)
        self.params = DiffusionParams(sigma0, gamma, {k: float(v) for k, v in zip(self.keys, h)})
        self.train_nll = float(res.fun)
        return self

    # ------------------------------------------------------------- predict
    def margin_pmf(self, df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        p = self.params
        T = self._totals(df)
        sigma = p.sigma0 * (T / T_REF[self.sport]) ** p.gamma
        fvec = self._field_vec(np.array([p.fields[k] for k in self.keys]))
        s = df.spread_home.to_numpy(dtype=float)
        mu = self._solve_mu(s, self._cover_target(df), sigma, fvec)
        return self._probs(mu, sigma, fvec), mu

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        out = np.full(len(df), np.nan)
        ok = df.spread_home.notna().to_numpy()
        if ok.any():
            P, _ = self.margin_pmf(df[ok])
            win = (P * (self.m > 0)).sum(1)
            loss = (P * (self.m < 0)).sum(1)
            out[ok] = win / (win + loss)            # ties push on a moneyline
        return out
