"""Walk-forward backtest. For each test season s, every model is fit only on
seasons before s. Kalman hyperparameters are tuned once on the tuning window
and frozen, so nothing from the test window leaks into any choice."""
from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from . import data, features, models
from .ratings import KALMAN_INIT, KalmanParams, tune_kalman
from .staking import StakePolicy, simulate

WINDOWS = {  # last tuning season, first test season
    "NFL": (2014, 2015),
    "NBA": (2014, 2015),   # NBA seasons are labeled by end year (2015 = 2014-15)
}
OUT = Path(__file__).resolve().parents[1] / "artifacts"


def eligible(F: pd.DataFrame) -> pd.Series:
    return F.played & F.p_mkt.notna() & F.home_win.isin([0.0, 1.0]) & (F.season > F.season.min())


def logloss(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def ece(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    tot = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            tot += m.mean() * abs(y[m].mean() - p[m].mean())
    return float(tot)


def calibration_bins(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        if m.sum() >= 20:
            out.append({"predicted": round(float(p[m].mean()), 4), "actual": round(float(y[m].mean()), 4), "n": int(m.sum())})
    return out


def paired_delta(y, p, p_ref, seed=0, n_boot=2000):
    """Mean log-loss difference (model - market) with a bootstrap 95% CI. Negative = model better."""
    d = logloss(y, p) - logloss(y, p_ref)
    rng = np.random.default_rng(seed)
    boots = d[rng.integers(0, len(d), size=(n_boot, len(d)))].mean(axis=1)
    return float(d.mean()), float(np.quantile(boots, 0.025)), float(np.quantile(boots, 0.975))


def prepare(sport: str, kalman: KalmanParams | None = None, games: pd.DataFrame | None = None):
    g = data.load(sport) if games is None else games
    last_tune, _ = WINDOWS[sport]
    if kalman is None:
        kalman = tune_kalman(g[g.season <= last_tune], KALMAN_INIT[sport])
    return features.build(g, sport, kalman), kalman


def walk_forward(sport: str, F: pd.DataFrame) -> pd.DataFrame:
    _, first_test = WINDOWS[sport]
    ok = eligible(F)
    preds, stack_w, xmkt_w, diff_p = [], [], [], []
    for s in sorted(F.loc[ok & (F.season >= first_test), "season"].unique()):
        tr, te = F[ok & (F.season < s)], F[ok & (F.season == s)].copy()
        for m in models.zoo(sport):
            m.fit(tr)
            te[f"p_{m.name}"] = m.predict(te)
            if m.name == "stack":
                stack_w.append({"season": int(s)} | m.weights)
            if m.name == "xmkt":
                xmkt_w.append({"season": int(s)} | m.weights)
            if m.name == "spread":
                dp = m.d.params
                diff_p.append({"season": int(s), "sigma0": dp.sigma0, "gamma": dp.gamma, "fields": dp.fields})
        preds.append(te)
    P = pd.concat(preds)
    P.attrs["stack_weights"] = stack_w
    P.attrs["xmkt_weights"] = xmkt_w
    P.attrs["diffusion_params"] = diff_p
    return P


def evaluate(sport: str, P: pd.DataFrame, policy: StakePolicy) -> dict:
    y = P.home_win.to_numpy()
    names = [c[2:] for c in P.columns if c.startswith("p_") and c not in ("p_mkt",)]
    rep = {"sport": sport, "games": int(len(P)), "seasons": [int(P.season.min()), int(P.season.max())],
           "avg_overround": float(P.overround.mean()), "models": {}}
    for n in names:
        p = P[f"p_{n}"].to_numpy()
        mean_d, lo, hi = paired_delta(y, p, P.p_market.to_numpy())
        r = {
            "log_loss": float(logloss(y, p).mean()), "brier": float(np.mean((p - y) ** 2)),
            "auc": float(roc_auc_score(y, p)), "ece": ece(y, p),
            "delta_vs_market": mean_d, "delta_lo": lo, "delta_hi": hi,
            "by_season": [{"season": int(s), "log_loss": float(logloss(y[m], p[m]).mean()),
                           "market": float(logloss(y[m], P.p_market.to_numpy()[m]).mean())}
                          for s in sorted(P.season.unique()) for m in [(P.season == s).to_numpy()]],
            "calibration": calibration_bins(y, p),
        }
        if n != "market":
            r["betting"] = simulate(P, f"p_{n}", policy)
        rep["models"][n] = r
    rep["stack_weights"] = P.attrs.get("stack_weights", [])
    rep["xmkt_weights"] = P.attrs.get("xmkt_weights", [])
    rep["diffusion_params"] = P.attrs.get("diffusion_params", [])
    return rep


def run(sport: str, policy: StakePolicy | None = None, save: bool = True) -> dict:
    t0 = time.time()
    policy = policy or StakePolicy()
    F, kp = prepare(sport)
    P = walk_forward(sport, F)
    rep = evaluate(sport, P, policy)
    rep["kalman_params"] = asdict(kp)
    rep["policy"] = asdict(policy)
    rep["runtime_s"] = round(time.time() - t0, 1)
    if save:
        OUT.mkdir(exist_ok=True)
        (OUT / f"backtest_{sport.lower()}.json").write_text(json.dumps(rep, indent=1, default=float))
        P.to_parquet(OUT / f"predictions_{sport.lower()}.parquet")
    return rep


def summary_table(rep: dict) -> pd.DataFrame:
    rows = []
    for n, r in rep["models"].items():
        b = r.get("betting", {})
        rows.append({"model": n, "log_loss": r["log_loss"], "d_vs_mkt": r["delta_vs_market"],
                     "d_ci": f"[{r['delta_lo']:+.4f}, {r['delta_hi']:+.4f}]", "brier": r["brier"], "ece": r["ece"],
                     "auc": r["auc"], "bets": b.get("bets"), "roi": b.get("roi"),
                     "roi_ci": f"[{b['roi_lo']:+.3f}, {b['roi_hi']:+.3f}]" if b else "", "kelly_x": b.get("kelly_final"),
                     "mdd": b.get("max_drawdown")})
    return pd.DataFrame(rows)


def vig_sensitivity(P: pd.DataFrame, model: str, policy: StakePolicy, levels=(None, 0.02, 0.01, 0.0)) -> list[dict]:
    """Re-price every game at a chosen overround around the de-vigged close.

    None = the actual historical prices. Lower levels approximate what line
    shopping across several books gets you. This isolates information edge
    (the model vs the fair price) from execution edge (the price you get).
    """
    from .odds import decimal_to_american
    out = []
    for k in levels:
        Q = P
        if k is not None:
            Q = P.copy()
            Q["ml_home"] = decimal_to_american(1 / (P.p_market * (1 + k)))
            Q["ml_away"] = decimal_to_american(1 / ((1 - P.p_market) * (1 + k)))
        b = simulate(Q, f"p_{model}", policy)
        out.append({"overround": "actual" if k is None else k, "bets": b["bets"], "roi": b["roi"],
                    "roi_lo": b["roi_lo"], "roi_hi": b["roi_hi"]})
    return out
