"""Probability models. Each exposes fit(train) and predict(df) -> P(home win).

The design principle: the closing market is the strongest single predictor in
sports, so the production model does not try to replace it. It starts from the
de-vigged price and learns how far, and when, to lean away from it.
"""
from __future__ import annotations

import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from .diffusion import SpreadDiffusion
from .features import feature_cols

EPS = 1e-4


def logit(p):
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + np.exp(-np.asarray(x, dtype=float)))


class Market:
    """Benchmark: Shin de-vigged closing price."""
    name = "market"

    def fit(self, tr):
        return self

    def predict(self, df):
        return df.p_mkt.to_numpy()


class Elo:
    name = "elo"

    def fit(self, tr):
        self.lr = LogisticRegression(C=1e6).fit(tr[["elo_diff"]], tr.home_win.astype(int))
        return self

    def predict(self, df):
        return self.lr.predict_proba(df[["elo_diff"]])[:, 1]


class KalmanLogit:
    """Bayesian ratings mapped to a win probability through a 2-parameter logistic."""
    name = "kalman"

    def fit(self, tr):
        self.lr = LogisticRegression(C=1e6).fit(tr[["k_z"]], tr.home_win.astype(int))
        return self

    def predict(self, df):
        return self.lr.predict_proba(df[["k_z"]])[:, 1]


def _lgb_params(seed=7):
    return dict(objective="binary", learning_rate=0.02, num_leaves=7, max_depth=3, min_child_samples=150,
                feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0,
                verbose=-1, seed=seed, deterministic=True, num_threads=4)


def _fit_lgb(tr, cols, params, init=None, max_rounds=1500, monotone=None):
    """Early-stop on the last training season, then refit on everything."""
    last = tr.season.max()
    fit_, val_ = tr[tr.season < last], tr[tr.season == last]
    p = dict(params)
    if monotone:
        p["monotone_constraints"] = [monotone.get(c, 0) for c in cols]
    dtr = lgb.Dataset(fit_[cols], fit_.home_win.astype(int), init_score=None if init is None else init(fit_))
    dva = lgb.Dataset(val_[cols], val_.home_win.astype(int), init_score=None if init is None else init(val_), reference=dtr)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = lgb.train(p, dtr, max_rounds, valid_sets=[dva], callbacks=[lgb.early_stopping(100, verbose=False)])
    rounds = max(b.best_iteration, 1)
    dall = lgb.Dataset(tr[cols], tr.home_win.astype(int), init_score=None if init is None else init(tr))
    return lgb.train(p, dall, rounds), rounds


class GBMFundamental:
    """Gradient boosting on ratings, rest, form and QB features. No market input."""
    name = "gbm_fund"

    def __init__(self, sport):
        self.cols = feature_cols(sport, market=False)

    def fit(self, tr):
        mono = {"k_mu": 1, "k_z": 1, "elo_diff": 1}
        self.b, self.rounds = _fit_lgb(tr, self.cols, _lgb_params(), monotone=mono)
        return self

    def predict(self, df):
        return self.b.predict(df[self.cols])


class Stack:
    """Market-anchored blend: logit p = a + b*logit(p_mkt) + c*logit(p_kalman).

    b near 1 and c near 0 means the market already knows what the ratings know.
    A positive c is the measured, out-of-sample value of the ratings.
    """
    name = "stack"

    def fit(self, tr):
        self.k = KalmanLogit().fit(tr)
        X = self._X(tr)
        self.lr = LogisticRegression(C=10.0).fit(X, tr.home_win.astype(int))
        return self

    def _X(self, df):
        return np.c_[logit(df.p_mkt), logit(self.k.predict(df))]

    def predict(self, df):
        return self.lr.predict_proba(self._X(df))[:, 1]

    @property
    def weights(self):
        return {"intercept": float(self.lr.intercept_[0]), "market": float(self.lr.coef_[0, 0]),
                "kalman": float(self.lr.coef_[0, 1])}


class ResidualGBM:
    """Boosting that starts at the market's log-odds (init_score) and only learns
    corrections from fundamentals. Heavily regularized; early-stopped."""
    name = "resid_gbm"

    def __init__(self, sport):
        self.cols = feature_cols(sport, market=False) + ["spread_home", "total"]

    def fit(self, tr):
        self.b, self.rounds = _fit_lgb(tr, self.cols, _lgb_params(seed=11), init=lambda d: logit(d.p_mkt), max_rounds=600)
        return self

    def predict(self, df):
        return sigmoid(logit(df.p_mkt) + self.b.predict(df[self.cols], raw_score=True))


_DIFF_CACHE: dict = {}


def _fit_diffusion(sport, tr):
    """One diffusion fit per training window, shared by the models that use it."""
    key = (sport, int(tr.season.max()), len(tr))
    if key not in _DIFF_CACHE:
        _DIFF_CACHE.clear()
        _DIFF_CACHE[key] = SpreadDiffusion(sport).fit(tr)
    return _DIFF_CACHE[key]


class SpreadImplied:
    """Moneyline priced only from the spread and total markets (random walk + key-number fields)."""
    name = "spread"

    def __init__(self, sport):
        self.sport = sport

    def fit(self, tr):
        self.d = _fit_diffusion(self.sport, tr)
        return self

    def predict(self, df):
        p = self.d.predict(df)
        return np.where(np.isnan(p), df.p_mkt.to_numpy(), p)


class CrossMarket:
    """Moneyline market, spread market and ratings in one 4-parameter logistic.

    A positive weight on the spread term means the spread market knows something
    the moneyline price has not absorbed: their disagreements are the edge.
    """
    name = "xmkt"

    def __init__(self, sport):
        self.sport = sport

    def fit(self, tr):
        self.s = SpreadImplied(self.sport).fit(tr)
        self.k = KalmanLogit().fit(tr)
        self.lr = LogisticRegression(C=10.0).fit(self._X(tr), tr.home_win.astype(int))
        return self

    def _X(self, df):
        return np.c_[logit(df.p_mkt), logit(self.s.predict(df)), logit(self.k.predict(df))]

    def predict(self, df):
        return self.lr.predict_proba(self._X(df))[:, 1]

    @property
    def weights(self):
        c = self.lr.coef_[0]
        return {"intercept": float(self.lr.intercept_[0]), "market": float(c[0]), "spread": float(c[1]), "kalman": float(c[2])}


def zoo(sport):
    return [Market(), Elo(), KalmanLogit(), GBMFundamental(sport), Stack(), ResidualGBM(sport),
            SpreadImplied(sport), CrossMarket(sport)]
