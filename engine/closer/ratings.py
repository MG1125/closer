"""Team strength models. Both are strictly online: a game's prediction is made
before any game on the same date updates the state, so there is no lookahead.

1. Elo with margin-of-victory multiplier (baseline).
2. Dynamic Bayesian ratings: a Kalman filter over every team's strength in
   points plus a shared home-field term. Strengths drift as a random walk in
   time, regress toward the mean between seasons, and every prediction comes
   with a variance, so the model knows when it is unsure (early season, after
   long layoffs, new rosters).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize


# ------------------------------------------------------------------ Elo
@dataclass
class EloParams:
    k: float = 20.0
    hfa: float = 55.0
    revert: float = 0.33


ELO_DEFAULTS = {"NFL": EloParams(k=20, hfa=48, revert=0.33), "NBA": EloParams(k=20, hfa=100, revert=0.25)}


def run_elo(g: pd.DataFrame, p: EloParams) -> pd.DataFrame:
    teams = pd.unique(pd.concat([g.home, g.away]))
    idx = {t: i for i, t in enumerate(teams)}
    r = np.full(len(teams), 1500.0)
    hi, ai = g.home.map(idx).to_numpy(), g.away.map(idx).to_numpy()
    neutral, margin = g.neutral.to_numpy(), g.margin.to_numpy()
    played, season = g.played.to_numpy(), g.season.to_numpy()
    out_diff = np.empty(len(g))
    last_season = None
    for d, rows in g.groupby("date", sort=True).indices.items():
        s = season[rows[0]]
        if last_season is not None and s != last_season:
            r = r + p.revert * (1500.0 - r)
        last_season = s
        dr = r[hi[rows]] - r[ai[rows]] + p.hfa * (1 - neutral[rows])
        out_diff[rows] = dr
        for j, row in enumerate(rows):
            if not played[row]:
                continue
            exp = 1 / (1 + 10 ** (-dr[j] / 400))
            m = margin[row]
            res = 1.0 if m > 0 else (0.0 if m < 0 else 0.5)
            win_dr = dr[j] if m > 0 else -dr[j]
            mult = np.log(abs(m) + 1) * 2.2 / (max(win_dr, -400) * 0.001 + 2.2) if m != 0 else 1.0
            delta = p.k * mult * (res - exp)
            r[hi[row]] += delta
            r[ai[row]] -= delta
    return pd.DataFrame({"elo_diff": out_diff, "elo_prob": 1 / (1 + 10 ** (-out_diff / 400))}, index=g.index)


# --------------------------------------------------------------- Kalman
@dataclass
class KalmanParams:
    prior_sd: float = 6.0       # initial spread of team strengths (points)
    q_day: float = 0.02         # random-walk variance added per day (points^2)
    carry: float = 0.7          # share of rating kept across the offseason
    season_sd: float = 3.0      # extra offseason uncertainty (roster turnover)
    obs_sd: float = 12.0        # game-to-game noise in margin (points)
    hfa0: float = 2.0           # starting home edge (points)
    hfa_sd: float = 1.0
    hfa_q_season: float = 0.15  # lets home edge drift between seasons
    cap: float = 21.0           # margin cap so garbage-time blowouts don't overreact


KALMAN_INIT = {
    "NFL": KalmanParams(prior_sd=5.0, q_day=0.01, carry=0.65, season_sd=3.0, obs_sd=12.5, hfa0=2.5, cap=21.0),
    "NBA": KalmanParams(prior_sd=5.0, q_day=0.03, carry=0.7, season_sd=3.0, obs_sd=11.5, hfa0=3.0, cap=25.0),
}

_TUNED = ("q_day", "carry", "season_sd", "obs_sd")


class KalmanRatings:
    """Full-covariance Kalman filter. State = n team strengths + 1 home-field term."""

    def __init__(self, params: KalmanParams):
        self.p = params

    def run(self, g: pd.DataFrame, return_state: bool = False):
        p = self.p
        teams = pd.unique(pd.concat([g.home, g.away]))
        idx = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        H = n  # index of home-field state
        theta = np.zeros(n + 1)
        theta[H] = p.hfa0
        P = np.diag(np.r_[np.full(n, p.prior_sd ** 2), p.hfa_sd ** 2])
        eye_n = np.eye(n)

        hi, ai = g.home.map(idx).to_numpy(), g.away.map(idx).to_numpy()
        home_flag = 1.0 - g.neutral.to_numpy()
        y_all = np.clip(g.margin.to_numpy(dtype=float), -p.cap, p.cap)
        played, season = g.played.to_numpy(), g.season.to_numpy()
        dates = g.date.to_numpy()

        mu_out, var_out = np.empty(len(g)), np.empty(len(g))
        obs_var = p.obs_sd ** 2
        last_season, last_date = None, None

        for d, rows in g.groupby("date", sort=True).indices.items():
            s = season[rows[0]]
            if last_season is not None and s != last_season:
                m = theta[:n].mean()
                theta[:n] = p.carry * (theta[:n] - m)
                P[:n, :n] = p.carry ** 2 * P[:n, :n] + p.season_sd ** 2 * eye_n
                P[H, H] += p.hfa_q_season
                P[:n, H] *= p.carry
                P[H, :n] *= p.carry
            elif last_date is not None:
                gap = min((dates[rows[0]] - last_date) / np.timedelta64(1, "D"), 14.0)
                P[:n, :n] += p.q_day * gap * eye_n
            last_season, last_date = s, dates[rows[0]]

            # Predict every game on this date before any update.
            for row in rows:
                h, a, f = hi[row], ai[row], home_flag[row]
                mu_out[row] = theta[h] - theta[a] + f * theta[H]
                var_out[row] = (P[h, h] + P[a, a] - 2 * P[h, a]
                                + f * f * P[H, H] + 2 * f * (P[h, H] - P[a, H]))
            # Update with results.
            for row in rows:
                if not played[row]:
                    continue
                h, a, f = hi[row], ai[row], home_flag[row]
                Ph = P[:, h] - P[:, a] + f * P[:, H]
                S = Ph[h] - Ph[a] + f * Ph[H] + obs_var
                resid = y_all[row] - (theta[h] - theta[a] + f * theta[H])
                K = Ph / S
                theta += K * resid
                P -= np.outer(K, Ph)

        out = pd.DataFrame({
            "k_mu": mu_out,
            "k_sd": np.sqrt(np.maximum(var_out, 1e-9)),              # uncertainty in the rating gap
            "k_pred_sd": np.sqrt(np.maximum(var_out, 1e-9) + obs_var),  # uncertainty in the margin
        }, index=g.index)
        if return_state:
            sd = np.sqrt(np.diag(P))
            state = pd.DataFrame({"team": teams, "rating": theta[:n], "sd": sd[:n]}).sort_values("rating", ascending=False)
            return out, state, {"hfa": float(theta[H]), "hfa_sd": float(sd[H])}
        return out

    # ---------------------------------------------------------------- fit
    def nll(self, g: pd.DataFrame, burn_seasons: int = 1) -> float:
        """Mean Gaussian negative log-likelihood of capped margins, after burn-in."""
        out = self.run(g)
        mask = g.played.to_numpy() & (g.season > g.season.min() + burn_seasons - 1).to_numpy()
        y = np.clip(g.margin.to_numpy(dtype=float), -self.p.cap, self.p.cap)[mask]
        v = (out.k_sd.to_numpy() ** 2 + self.p.obs_sd ** 2)[mask]
        return float(np.mean(0.5 * np.log(2 * np.pi * v) + (y - out.k_mu.to_numpy()[mask]) ** 2 / (2 * v)))


def tune_kalman(g: pd.DataFrame, init: KalmanParams, maxiter: int = 120) -> KalmanParams:
    """Maximum-likelihood fit of the drift/noise parameters on a tuning window only."""
    base = asdict(init)

    def unpack(x):
        d = dict(base)
        d["q_day"] = float(np.exp(x[0]))
        d["carry"] = float(1 / (1 + np.exp(-x[1])))
        d["season_sd"] = float(np.exp(x[2]))
        d["obs_sd"] = float(np.exp(x[3]))
        return KalmanParams(**d)

    x0 = np.array([np.log(init.q_day), np.log(init.carry / (1 - init.carry)), np.log(init.season_sd), np.log(init.obs_sd)])
    res = minimize(lambda x: KalmanRatings(unpack(x)).nll(g), x0, method="Nelder-Mead",
                   options={"maxiter": maxiter, "xatol": 1e-3, "fatol": 1e-5})
    return unpack(res.x)
