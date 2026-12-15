"""NBA player points props.

Points are minutes times a scoring rate, so Closer projects both from games strictly before the
one being priced, then adjusts for the game itself: rest, a return from absence, the opponent's
defense and the team's implied total from the spread and total (pace and game script). A
gradient-boosted model with a Poisson loss turns those into an expected score, and a negative
binomial around it, with its width fitted from past misses, prices any over/under line.

Training history: nba.com box scores 2010-11 to 2023-24 (github.com/NocturneBear/NBA-Data-2010-2024)
joined to the closing spread and total from the NBA odds file Closer already uses.
Live (on the Mac): ESPN box scores for this season and The Odds API's player_points lines.

    python -m closer.cli props --train     # walk-forward backtest + fit the production model
    python -m closer.cli props --dry-run   # price today's lines and print them, write nothing
    python -m closer.cli props             # price today's lines -> web/props.js
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "nba_players"
CACHE = ROOT / "data" / "cache"
ART = ROOT / "artifacts"
WEB = ROOT.parent / "web"
ET = ZoneInfo("America/New_York")
HIST_URL = "https://raw.githubusercontent.com/NocturneBear/NBA-Data-2010-2024/main/"
HIST_FILES = [f"regular_season_box_scores_2010_2024_part_{i}.csv" for i in (1, 2, 3)]

TRI_FIX = {"NJN": "BKN", "BRK": "BKN", "NOH": "NOP", "NOK": "NOP", "NO": "NOP", "PHO": "PHX", "GS": "GSW",
           "SA": "SAS", "NY": "NYK", "UTAH": "UTA", "WSH": "WAS", "CHH": "CHA"}

FEATURES = ["min_ewm", "min_season", "min_last", "start_ewm", "ppm_ewm", "ppm_season", "pts_ewm", "pts_l10",
            "usg_ewm", "fg3_share", "n_season", "missed", "rest", "b2b", "home", "imp_ratio", "team_imp",
            "opp_factor", "mu0"]
MODEL_VERSION = "props-nba-1"
LEAGUE_PPM = 0.46          # league points per minute among rotation players; the shrinkage target


# ------------------------------------------------------------------ history
def fetch_history(raw: Path = RAW) -> None:
    import urllib.request
    raw.mkdir(parents=True, exist_ok=True)
    for f in HIST_FILES:
        if not (raw / f).exists():
            urllib.request.urlretrieve(HIST_URL + f, raw / f)


def _minutes(x) -> float:
    if not isinstance(x, str) or not x:
        return 0.0
    if ":" in x:
        m, s = x.split(":", 1)
        return float(m or 0) + float(s or 0) / 60
    try:
        return float(x)
    except ValueError:
        return 0.0


def load_history(raw: Path = RAW) -> pd.DataFrame:
    """One row per player per game (DNPs included), in Closer's canonical player-game shape."""
    fs = [raw / f for f in HIST_FILES]
    df = pd.concat([pd.read_csv(f, low_memory=False) for f in fs], ignore_index=True)
    tok = df.matchup.str.split()
    out = pd.DataFrame({
        "season": df.season_year.str[:4].astype(int) + 1,       # end-year labels, like the rest of Closer
        "date": pd.to_datetime(df.game_date),
        "game_id": df.gameId.astype(str),
        "team": df.teamTricode.replace(TRI_FIX),
        "opp": tok.str[-1].replace(TRI_FIX),
        "home": df.matchup.str.contains(" vs. ").astype(int),
        "player_id": "nba_" + df.personId.astype(str),
        "player": df.personName,
        "starter": df.position.fillna("").astype(str).str.len().gt(0).astype(int),
        "minutes": df.minutes.map(_minutes),
        "points": df.points.astype(float),
        "fga": df.fieldGoalsAttempted.astype(float),
        "fta": df.freeThrowsAttempted.astype(float),
        "fg3a": df.threePointersAttempted.astype(float),
    })
    out["played"] = (out.minutes > 0).astype(int)
    return out.drop_duplicates(["game_id", "player_id"]).sort_values(["date", "game_id"]).reset_index(drop=True)


def team_games(P: pd.DataFrame, lines: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per team per game: points for and against, plus the implied team total when a line exists."""
    t = P.groupby(["game_id", "date", "season", "team", "opp", "home"], as_index=False).points.sum()
    t = t.merge(t[["game_id", "team", "points"]].rename(columns={"team": "opp", "points": "allowed"}),
                on=["game_id", "opp"], how="left")
    t["team_imp"] = np.nan
    if lines is not None and len(lines):
        L = lines[["date", "home", "away", "spread_home", "total"]].dropna()
        L = L[L.total.between(160, 280) & (L.spread_home.abs() <= 25)]     # drop scrape errors
        h = L.rename(columns={"home": "team", "away": "opp"}).assign(
            team_imp=lambda d: d.total / 2 + d.spread_home / 2)[["date", "team", "opp", "team_imp"]]
        a = L.rename(columns={"away": "team", "home": "opp"}).assign(
            team_imp=lambda d: d.total / 2 - d.spread_home / 2)[["date", "team", "opp", "team_imp"]]
        imp = pd.concat([h, a]).drop_duplicates(["date", "team", "opp"])
        t = t.drop(columns="team_imp").merge(imp, on=["date", "team", "opp"], how="left")
    return t.sort_values(["team", "date"]).reset_index(drop=True)


# ------------------------------------------------------------------ features
def _team_context(T: pd.DataFrame) -> pd.DataFrame:
    """Pre-game team values: scoring form, schedule spot, opponent defense. Shifted, so no lookahead."""
    T = T.sort_values(["team", "date"]).copy()
    g = T.groupby("team", sort=False)
    T["team_idx"] = g.cumcount()
    T["team_pts_ewm"] = g.points.transform(lambda s: s.shift(1).ewm(halflife=8, min_periods=1).mean())
    T["allowed_ewm"] = g.allowed.transform(lambda s: s.shift(1).ewm(halflife=8, min_periods=1).mean())
    T["b2b"] = (g.date.diff().dt.days <= 1).astype(int)
    # League scoring level before each date, per season, from completed games only.
    daily = T.groupby(["season", "date"]).points.agg(["sum", "count"]).reset_index()
    daily["lg"] = (daily.groupby("season")["sum"].cumsum().shift(1) / daily.groupby("season")["count"].cumsum().shift(1))
    daily.loc[daily.season != daily.season.shift(1), "lg"] = np.nan
    daily["lg"] = daily.groupby("season").lg.ffill()
    T = T.merge(daily[["season", "date", "lg"]], on=["season", "date"], how="left")
    opp = T[["game_id", "team", "allowed_ewm"]].rename(columns={"team": "opp", "allowed_ewm": "opp_allowed_ewm"})
    T = T.merge(opp, on=["game_id", "opp"], how="left")
    lg = T.lg.fillna(T.team_pts_ewm)
    T["opp_factor"] = T.opp_allowed_ewm / lg
    T["imp_ratio"] = T.team_imp / T.team_pts_ewm
    return T[["game_id", "team", "team_idx", "b2b", "team_imp", "imp_ratio", "opp_factor", "team_pts_ewm"]]


def build_features(P: pd.DataFrame, T: pd.DataFrame) -> pd.DataFrame:
    """Pre-game features for every player-game. Player rates use games played before this one only."""
    ctx = _team_context(T)
    X = P.merge(ctx, on=["game_id", "team"], how="left").sort_values(["player_id", "date"]).reset_index(drop=True)
    pl = X[X.played == 1].copy()
    g = pl.groupby("player_id", sort=False)
    ew = lambda col, hl: g[col].transform(lambda s: s.shift(1).ewm(halflife=hl, min_periods=1).mean())
    pl["min_ewm"] = ew("minutes", 4)
    pl["start_ewm"] = ew("starter", 4)
    pl["pts_ewm"] = ew("points", 5)
    pl["min_last"] = g.minutes.shift(1)
    m10, p10 = ew("minutes", 10), ew("points", 10)
    pl["ppm_ewm"] = p10 / m10.replace(0, np.nan)
    pl["usg_ewm"] = (ew("fga", 10) + 0.44 * ew("fta", 10)) / m10.replace(0, np.nan)
    pl["fg3_share"] = ew("fg3a", 10) / ew("fga", 10).replace(0, np.nan)
    pl["pts_l10"] = g.points.transform(lambda s: s.shift(1).rolling(10, min_periods=3).mean())
    gs = pl.groupby(["player_id", "season"], sort=False)
    pl["n_season"] = gs.cumcount()
    cm, cp = gs.minutes.cumsum() - pl.minutes, gs.points.cumsum() - pl.points
    pl["min_season"] = (cm / pl.n_season.replace(0, np.nan))
    # Season scoring rate shrunk toward the league rate, weight grows with minutes played.
    pl["ppm_season"] = (cp + LEAGUE_PPM * 120) / (cm + 120)
    pl["prev_team_idx"] = g.team_idx.shift(1)
    pl["prev_season"] = g.season.shift(1)
    pl["prev_date"] = g.date.shift(1)
    same = pl.prev_season == pl.season
    pl["missed"] = np.where(same, (pl.team_idx - pl.prev_team_idx - 1).clip(0, 10), 10)
    pl["rest"] = np.where(same, (pl.date - pl.prev_date).dt.days.clip(1, 10), 10)
    pl["n_prior"] = g.cumcount()
    ppm = pl.ppm_ewm.fillna(pl.ppm_season)
    pl["mu0"] = pl.min_ewm * (0.5 * ppm + 0.5 * pl.ppm_season)
    return pl.reset_index(drop=True)


# ------------------------------------------------------------------ model
def _lgb_params(seed: int = 7) -> dict:
    return {"objective": "poisson", "learning_rate": 0.04, "num_leaves": 31, "min_data_in_leaf": 300,
            "feature_fraction": 0.85, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 5.0,
            "verbose": -1, "seed": seed, "num_threads": 2}


def fit_mean(tr: pd.DataFrame, max_rounds: int = 1500):
    """Poisson-loss boosting for expected points.

    The last training season is held out for early stopping, and the held-out model's predictions on it
    are returned too: they are honest out-of-sample misses, which is what the shape of the
    distribution is fitted from. The final model is then refit on every training season.
    """
    import lightgbm as lgb
    last = tr.season.max()
    fit, val = tr[tr.season < last], tr[tr.season == last].copy()
    ds = lgb.Dataset(fit[FEATURES], fit.points)
    dv = lgb.Dataset(val[FEATURES], val.points, reference=ds)
    b = lgb.train(_lgb_params(), ds, num_boost_round=max_rounds, valid_sets=[dv],
                  callbacks=[lgb.early_stopping(60, verbose=False)])
    rounds = b.best_iteration or max_rounds
    val["mu"] = b.predict(val[FEATURES], num_iteration=rounds)
    full = lgb.train(_lgb_params(), lgb.Dataset(tr[FEATURES], tr.points), num_boost_round=rounds)
    return full, val


LEVELS = np.linspace(0.0025, 0.9975, 200)


def fit_shape(y: np.ndarray, mu: np.ndarray, nbins: int = 8) -> dict:
    """The distribution of misses, by projection size, from out-of-sample predictions.

    Misses are standardized, z = (points - mu) / sqrt(mu), and their quantiles kept for each band of mu.
    Real scoring is less skewed than a negative binomial at high projections and more skewed at low
    ones (a bench player can go off; a starter rarely doubles his average), and this keeps that shape.
    """
    mu = np.asarray(mu, float)
    s = np.sqrt(np.maximum(mu, 1.0))
    z = (np.asarray(y, float) - mu) / s
    edges = np.quantile(mu, np.linspace(0, 1, nbins + 1))
    idx = np.clip(np.searchsorted(edges, mu, side="right") - 1, 0, nbins - 1)
    centers, table = [], []
    for k in range(nbins):
        m = idx == k
        centers.append(float(np.median(mu[m])))
        table.append(np.quantile(z[m], LEVELS).round(4).tolist())
    return {"centers": centers, "q": table, "levels": LEVELS.round(5).tolist(), "bias": float(np.mean(y - mu))}


def _cdf(zs: np.ndarray, mu: np.ndarray, shape: dict) -> np.ndarray:
    """P(z_miss <= zs), interpolated in z within a band and linearly in mu between bands."""
    c = np.asarray(shape["centers"])
    Q = np.asarray(shape["q"])
    L = np.asarray(shape["levels"])
    F = np.array([np.interp(zs, Q[k], L, left=0.0, right=1.0) for k in range(len(c))])   # bands x n
    pos = np.interp(mu, c, np.arange(len(c)))
    lo = np.floor(pos).astype(int)
    hi = np.minimum(lo + 1, len(c) - 1)
    w = pos - lo
    n = np.arange(len(mu))
    return (1 - w) * F[lo, n] + w * F[hi, n]


def prob_over(mu, line, shape: dict) -> tuple[np.ndarray, np.ndarray]:
    """P(points > line) and P(points == line) (a push, only on whole-number lines)."""
    mu = np.maximum(np.atleast_1d(np.asarray(mu, float)), 0.5)
    line = np.atleast_1d(np.asarray(line, float)) * np.ones_like(mu)
    s = np.sqrt(np.maximum(mu, 1.0))
    whole = np.isclose(line, np.round(line))
    hi = np.where(whole, line + 0.5, line)
    lo = np.where(whole, line - 0.5, line)
    over = 1 - _cdf((hi - mu) / s, mu, shape)
    push = np.where(whole, _cdf((hi - mu) / s, mu, shape) - _cdf((lo - mu) / s, mu, shape), 0.0)
    return np.clip(over, 0.001, 0.999), np.clip(push, 0.0, 1.0)


def eligible(F: pd.DataFrame) -> pd.Series:
    """Rows we learn from: enough history to have rates."""
    return (F.n_prior >= 3) & F.min_ewm.notna()


def prop_like(F: pd.DataFrame) -> pd.Series:
    """Rows that look like games a book would post a points line for: rotation players with a track record."""
    return eligible(F) & (F.n_season >= 5) & (F.min_ewm >= 18)


# ------------------------------------------------------------------ backtest
def _logloss(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(np.mean(-(y * np.log(p) + (1 - y) * np.log(1 - p))))


def backtest(F: pd.DataFrame, first_test: int = 2014, window: int = 6) -> tuple[dict, pd.DataFrame]:
    """Walk forward by season. Each season is predicted by a model fit only on the seasons before it.

    There are no free historical prop prices, so lines are stood in for by the player's last-10 average
    rounded to the half point (roughly where a naive line would sit). That tests whether the
    probabilities are calibrated and sharper than the average; it does not test profit against books.
    """
    E = F[eligible(F)]
    rows, out = [], []
    for s in sorted(E.season.unique()):
        if s < first_test:
            continue
        tr = E[(E.season < s) & (E.season >= s - window)]
        te = F[prop_like(F) & (F.season == s) & F.pts_l10.notna()].copy()
        b, val = fit_mean(tr)
        v = val[prop_like(val)]
        shape = fit_shape(v.points.to_numpy(), v.mu.to_numpy())
        te["mu"] = b.predict(te[FEATURES])
        te["line"] = np.floor(te.pts_l10) + 0.5
        te["p_over"], _ = prob_over(te.mu, te.line, shape)
        te["p_base"], _ = prob_over(te.pts_l10, te.line, shape)
        y = (te.points > te.line).astype(float).to_numpy()
        rows.append({
            "season": int(s), "n": int(len(te)),
            "mae_model": round(float(np.mean(np.abs(te.points - te.mu))), 3),
            "mae_last10": round(float(np.mean(np.abs(te.points - te.pts_l10))), 3),
            "mae_season": round(float(np.mean(np.abs(te.points - te.min_season.fillna(te.min_ewm) * te.ppm_season))), 3),
            "logloss_model": round(_logloss(y, te.p_over.to_numpy()), 4),
            "logloss_last10": round(_logloss(y, te.p_base.to_numpy()), 4),
            "over_rate": round(float(y.mean()), 4),
        })
        out.append(te[["season", "date", "player", "team", "opp", "points", "mu", "line", "p_over", "p_base", "pts_l10", "min_ewm"]])
    P = pd.concat(out, ignore_index=True)
    return {"seasons": rows, **_summary(P)}, P


def _summary(P: pd.DataFrame) -> dict:
    y = (P.points > P.line).astype(float).to_numpy()
    cal = []
    edges = np.linspace(0, 1, 11)
    idx = np.clip(np.digitize(P.p_over, edges) - 1, 0, 9)
    for k in range(10):
        m = idx == k
        if m.sum() >= 200:
            cal.append({"predicted": round(float(P.p_over[m].mean()), 4), "actual": round(float(y[m].mean()), 4), "n": int(m.sum())})
    strong = {}
    for t in (0.55, 0.60, 0.65):
        mo, mu_ = P.p_over >= t, P.p_over <= 1 - t
        strong[f"{t:.2f}"] = {"over_n": int(mo.sum()), "over_hit": round(float(y[mo].mean()), 4) if mo.any() else None,
                               "under_n": int(mu_.sum()), "under_hit": round(float(1 - y[mu_].mean()), 4) if mu_.any() else None}
    return {
        "n": int(len(P)),
        "mae_model": round(float(np.mean(np.abs(P.points - P.mu))), 3),
        "mae_last10": round(float(np.mean(np.abs(P.points - P.pts_l10))), 3),
        "logloss_model": round(_logloss(y, P.p_over.to_numpy()), 4),
        "logloss_last10": round(_logloss(y, P.p_base.to_numpy()), 4),
        "logloss_coinflip": round(_logloss(y, np.full(len(y), 0.5)), 4),
        "calibration": cal,
        "confident": strong,
    }


def train(save: bool = True, window: int = 6) -> dict:
    """Backtest, then fit the production model on the most recent seasons and save it."""
    from . import data
    fetch_history()
    P = load_history()
    T = team_games(P, data.load("NBA"))
    F = build_features(P, T)
    rep, preds = backtest(F, window=window)
    E = F[eligible(F)]
    last = int(E.season.max())
    tr = E[E.season > last - window]
    b, val = fit_mean(tr)
    v = val[prop_like(val)]
    shape = fit_shape(v.points.to_numpy(), v.mu.to_numpy())
    imp = dict(zip(FEATURES, (b.feature_importance("gain") / b.feature_importance("gain").sum()).round(4).tolist()))
    meta = {"version": MODEL_VERSION, "trained_through": last, "train_seasons": [last - window + 1, last],
            "shape": shape, "features": FEATURES, "importance": imp, "backtest": rep,
            "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if save:
        ART.mkdir(exist_ok=True)
        b.save_model(str(ART / "props_nba_model.txt"))
        (ART / "props_nba_meta.json").write_text(json.dumps(meta, indent=1))
        preds.to_parquet(ART / "props_nba_backtest.parquet")
    return meta


def load_model():
    import lightgbm as lgb
    meta = json.loads((ART / "props_nba_meta.json").read_text())
    return lgb.Booster(model_file=str(ART / "props_nba_model.txt")), meta


# ------------------------------------------------------------------ live: this season's box scores (ESPN)
DIAG: dict = {}      # what the last live run saw, published with props.js so a bad refresh can be read from the page
ESPN_SB = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={ymd}"
ESPN_SUM = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={eid}"
ODDS_EVENTS = "https://api.the-odds-api.com/v4/sports/basketball_nba/events"
ODDS_EVENT = "https://api.the-odds-api.com/v4/sports/basketball_nba/events/{eid}/odds"


def _made_att(x) -> float:
    """'8-15' -> 15 (attempts)."""
    if isinstance(x, str) and "-" in x:
        try:
            return float(x.split("-")[1])
        except ValueError:
            return 0.0
    return 0.0


def _num(x) -> float:
    try:
        return float(str(x).replace("+", ""))
    except (TypeError, ValueError):
        return 0.0


def parse_box(js: dict, day: pd.Timestamp, season: int, eid: str, home: str, away: str) -> list[dict]:
    """ESPN game summary -> canonical player-game rows (DNPs kept with zero minutes)."""
    from .live import ESPN_FIX
    fix = ESPN_FIX["NBA"]
    rows = []
    for side in js.get("boxscore", {}).get("players", []):
        team = fix.get(side.get("team", {}).get("abbreviation", ""), side.get("team", {}).get("abbreviation", ""))
        opp = away if team == home else home
        for block in side.get("statistics", []):
            names = [str(n).upper() for n in (block.get("names") or block.get("labels") or [])]
            keys = [str(k) for k in (block.get("keys") or [])]

            def col(label, key):
                if label in names:
                    return names.index(label)
                for i, k in enumerate(keys):
                    if k == key or k.startswith(key):
                        return i
                return None
            i_min, i_pts = col("MIN", "minutes"), col("PTS", "points")
            i_fg, i_ft, i_3 = col("FG", "fieldGoalsMade"), col("FT", "freeThrowsMade"), col("3PT", "threePointFieldGoalsMade")
            if i_min is None or i_pts is None:
                continue
            for a in block.get("athletes", []):
                st = a.get("stats") or []
                dnp = bool(a.get("didNotPlay")) or not st
                get = lambda i: st[i] if (i is not None and i < len(st)) else None
                minutes = 0.0 if dnp else _minutes(str(get(i_min) or "0"))
                ath = a.get("athlete", {})
                rows.append({
                    "season": season, "date": day, "game_id": f"espn_{eid}", "team": team, "opp": opp,
                    "home": int(team == home), "player_id": f"espn_{ath.get('id')}", "player": ath.get("displayName", ""),
                    "starter": int(bool(a.get("starter"))), "minutes": minutes,
                    "points": 0.0 if dnp else _num(get(i_pts)), "fga": 0.0 if dnp else _made_att(get(i_fg)),
                    "fta": 0.0 if dnp else _made_att(get(i_ft)), "fg3a": 0.0 if dnp else _made_att(get(i_3)),
                    "played": int(minutes > 0),
                })
    return rows


def season_label(d: date) -> int:
    return d.year + 1 if d.month >= 8 else d.year


def espn_season_logs(today: date | None = None, get=None, verbose: bool = True) -> pd.DataFrame:
    """Every completed regular-season game this season, one row per player. Finished days are cached."""
    from .live import ESPN_FIX, _get
    get = get or _get
    fix = ESPN_FIX["NBA"]
    today = today or datetime.now(ET).date()
    season = season_label(today)
    d, end = date(season - 1, 10, 1), today - timedelta(days=1)
    CACHE.mkdir(parents=True, exist_ok=True)
    rows, n_new, n_bad, first_bad = [], 0, 0, None
    while d <= end:
        ymd = d.strftime("%Y%m%d")
        hit = CACHE / f"espn_NBA_{ymd}.json"
        if hit.exists():
            sb = json.loads(hit.read_text())
        else:
            sb = get(ESPN_SB.format(ymd=ymd))
            if d < today - timedelta(days=1):
                hit.write_text(json.dumps(sb))
        for ev in sb.get("events", []):
            try:
                if ev.get("season", {}).get("type", 2) != 2:
                    continue
                comp = ev["competitions"][0]
                if not comp["status"]["type"]["completed"]:
                    continue
                eid = ev.get("id") or comp.get("id")
                if not eid:
                    raise KeyError(f"no id (event keys {sorted(ev)[:8]})")
                side = {c["homeAway"]: fix.get(c["team"]["abbreviation"], c["team"]["abbreviation"]) for c in comp["competitors"]}
                box = CACHE / f"espn_nba_box_{eid}.json"
                if box.exists():
                    js = json.loads(box.read_text())
                else:
                    js = get(ESPN_SUM.format(eid=eid))
                    box.write_text(json.dumps({"boxscore": js.get("boxscore", {})}))
                    n_new += 1
                got = parse_box(js, pd.Timestamp(d), season, eid, side["home"], side["away"])
                if not got:
                    raise ValueError("box score had no players")
                rows += got
            except Exception as e:                    # one bad game shouldn't sink the refresh
                n_bad += 1
                first_bad = first_bad or f"{ymd}: {_clean(e)}"
                if verbose:
                    print(f"ESPN game on {ymd} skipped: {_clean(e)}")
        d += timedelta(days=1)
    DIAG["espn"] = {"player_rows": len(rows), "new_box_scores": n_new, "skipped_games": n_bad, "first_skip": first_bad}
    if verbose:
        print(f"ESPN: {len(rows)} player rows this season ({n_new} new box scores fetched, {n_bad} skipped)")
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ live: lines (The Odds API)
def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", " ", s)
    return " ".join(s.split())


def fetch_prop_lines(api_key: str, get=None, hours: float = 30.0, now: datetime | None = None,
                     market: str = "player_points", regions: str = "us") -> tuple[list[dict], int]:
    """Today's events and their player_points lines. Listing events is free; each event's odds cost one credit."""
    import urllib.parse
    from .live import _get
    get = get or _get
    now = now or datetime.now(timezone.utc)
    events = get(ODDS_EVENTS + "?" + urllib.parse.urlencode({"apiKey": api_key}))
    out, calls = [], 0
    for ev in events:
        t = pd.Timestamp(ev["commence_time"]).to_pydatetime()
        if not (now <= t <= now + timedelta(hours=hours)):
            continue
        q = urllib.parse.urlencode({"apiKey": api_key, "regions": regions, "markets": market, "oddsFormat": "american"})
        try:
            js = get(ODDS_EVENT.format(eid=ev["id"]) + "?" + q)
        except Exception as e:
            print(f"lines for {ev.get('away_team')} at {ev.get('home_team')} unavailable: {_clean(e)}")
            continue
        calls += 1
        out.append({"id": ev["id"], "start": ev["commence_time"], "home_team": ev["home_team"], "away_team": ev["away_team"],
                    "bookmakers": js.get("bookmakers", [])})
    return out, calls


def collect_lines(event: dict, market: str = "player_points") -> dict:
    """{player name: {point: {book: (over_price, under_price)}}} for one event."""
    lines: dict = {}
    for bk in event.get("bookmakers", []):
        for m in bk.get("markets", []):
            if m.get("key") != market:
                continue
            for o in m.get("outcomes", []):
                who, pt, side = o.get("description"), o.get("point"), o.get("name")
                if who is None or pt is None or side not in ("Over", "Under"):
                    continue
                cell = lines.setdefault(who, {}).setdefault(float(pt), {}).setdefault(bk.get("title", bk.get("key")), [None, None])
                cell[0 if side == "Over" else 1] = int(o["price"])
    return lines


def _dec(ml: float) -> float:
    return 1 + ml / 100 if ml > 0 else 1 + 100 / abs(ml)


def summarize_point(books: dict) -> dict:
    """No-vig over chance (median across books with both sides) and the best price on each side."""
    fair, best_o, best_u = [], None, None
    for book, (o, u) in books.items():
        if o is not None and u is not None:
            io, iu = 1 / _dec(o), 1 / _dec(u)
            fair.append(io / (io + iu))
        if o is not None and (best_o is None or _dec(o) > _dec(best_o[0])):
            best_o = (o, book)
        if u is not None and (best_u is None or _dec(u) > _dec(best_u[0])):
            best_u = (u, book)
    return {"books": len(fair), "p_over_mkt": float(np.median(fair)) if fair else None,
            "over": {"price": best_o[0], "book": best_o[1]} if best_o else None,
            "under": {"price": best_u[0], "book": best_u[1]} if best_u else None}


# ------------------------------------------------------------------ live: price today's lines
def price_today(events: list[dict], logs: pd.DataFrame, games: pd.DataFrame | None, booster, meta: dict,
                today: date | None = None) -> dict:
    """Project every player with a line, then price each line the books offer."""
    from .live import NBA_ABBR
    today = today or datetime.now(ET).date()
    season = season_label(today)
    shape = meta["shape"]
    logs = logs.copy()
    played = logs[logs.played == 1].sort_values("date")
    latest = played.groupby("player_id").tail(1).set_index("player_id")
    by_name: dict[str, list[str]] = {}
    for pid, r in latest.iterrows():
        by_name.setdefault(norm_name(r.player), []).append(pid)

    # One synthetic row per player for today's game; features only look at earlier rows.
    want, unmatched, ev_info = [], [], {}
    for ev in events:
        home, away = NBA_ABBR.get(ev["home_team"]), NBA_ABBR.get(ev["away_team"])
        ev_info[ev["id"]] = (home, away)
        for who in collect_lines(ev):
            # Same name on two players: take the one whose current team is in this game.
            pid = next((c for c in by_name.get(norm_name(who), []) if latest.loc[c, "team"] in (home, away)), None)
            if pid is None:
                unmatched.append(who)
                continue
            team = latest.loc[pid, "team"]
            opp = away if team == home else home
            want.append({"season": season, "date": pd.Timestamp(today), "game_id": f"today_{ev['id']}", "team": team,
                         "opp": opp, "home": int(team == home), "player_id": pid, "player": latest.loc[pid, "player"],
                         "starter": 0, "minutes": 0.0, "points": 0.0, "fga": 0.0, "fta": 0.0, "fg3a": 0.0,
                         "played": 1, "event": ev["id"], "book_name": who})
    if not want:
        return {"games": [], "unmatched": sorted(set(unmatched))}
    W = pd.DataFrame(want).drop_duplicates(["event", "player_id"])
    # Today's other team rows so team context lines up (no box score yet, zero placeholders).
    allp = pd.concat([logs, W.drop(columns=["event", "book_name"])], ignore_index=True)
    lines = None
    if games is not None and len(games):
        lines = games.assign(date=pd.Timestamp(today))[["date", "home", "away", "spread_home", "total"]]
    T = team_games(allp, lines)
    F = build_features(allp, T)
    F = F[F.game_id.str.startswith("today_")].merge(W[["player_id", "event", "book_name"]], on="player_id")
    F["mu"] = booster.predict(F[FEATURES])

    out = []
    for eid, grp in F.groupby("event"):
        ev = next(e for e in events if e["id"] == eid)
        L = collect_lines(ev)
        home, away = ev_info[eid]
        players = []
        for r in grp.itertuples():
            if r.n_prior < 3 or pd.isna(r.min_ewm):
                continue                              # too little history this season to project
            pts = []
            for point, books in sorted(L.get(r.book_name, {}).items()):
                s = summarize_point(books)
                po, push = prob_over(r.mu, point, shape)
                pts.append({"point": point, **s, "p_over_model": round(float(po[0]), 4), "push": round(float(push[0]), 4)})
            if not pts:
                continue
            main = max(pts, key=lambda p: (p["books"], -abs(p["point"] - r.mu)))
            players.append({"name": r.player, "team": r.team, "opp": r.opp, "proj": round(float(r.mu), 1),
                            "min_recent": round(float(r.min_ewm), 1), "avg_l10": None if pd.isna(r.pts_l10) else round(float(r.pts_l10), 1),
                            "games": int(r.n_season), "b2b": int(r.b2b), "missed": int(r.missed),
                            "main": main["point"], "lines": pts})
        players.sort(key=lambda p: -p["proj"])
        out.append({"id": eid, "start": ev["start"], "home": home, "away": away, "players": players})
    out.sort(key=lambda g: g["start"])
    return {"games": out, "unmatched": sorted(set(unmatched))}


def build(api_key: str | None = None, web: Path = WEB, dry_run: bool = False, get=None, today: date | None = None) -> dict:
    """Price today's points lines and write web/props.js (window.CLOSER_PROPS)."""
    import os
    key = api_key or os.environ.get("ODDS_API_KEY")
    now = datetime.now(timezone.utc)
    payload = {"generated_at": now.isoformat(timespec="seconds"), "games": [], "note": None}
    if not (ART / "props_nba_model.txt").exists():
        payload["note"] = "Props model not trained yet. Run: python -m closer.cli props --train"
    elif not key:
        payload["note"] = "Player props need The Odds API key (ODDS_API_KEY in engine/.env)."
    else:
        try:
            payload.update(_price(key, get, today))
        except Exception as e:
            import traceback
            traceback.print_exc()
            payload["note"] = f"Props failed on the last refresh ({_clean(e)}). Game lines are unaffected."
            payload["diag"] = DIAG
    if dry_run:
        for gm in payload["games"]:
            print(f"\n{gm['away']} @ {gm['home']}  {gm['start']}")
            for p in gm["players"][:12]:
                m = next(x for x in p["lines"] if x["point"] == p["main"])
                print(f"  {p['name']:<24} proj {p['proj']:>5}  line {m['point']:>5}  model over {m['p_over_model']:.1%}"
                      f"  market {m['p_over_mkt'] if m['p_over_mkt'] is None else format(m['p_over_mkt'], '.1%')}  books {m['books']}")
        print("\nnote:", payload["note"], "| unmatched names:", len(payload.get("unmatched", [])), "| credits:", payload.get("credits_used"))
        return payload
    web.mkdir(parents=True, exist_ok=True)
    (web / "props.js").write_text("window.CLOSER_PROPS = " + json.dumps(payload, separators=(",", ":")) + ";\n")
    print(f"wrote {web / 'props.js'}: {sum(len(g['players']) for g in payload['games'])} players in {len(payload['games'])} games")
    return payload


def _clean(e: Exception) -> str:
    """An error message safe to publish: no API key, one line, short, with where it happened."""
    import traceback
    where = ""
    tb = traceback.extract_tb(e.__traceback__) if e.__traceback__ else []
    if tb:
        f = tb[-1]
        where = f" at {Path(f.filename).name}:{f.lineno} in {f.name}"
    msg = re.sub(r"apiKey=[^&\s]+", "apiKey=…", f"{type(e).__name__}: {e}{where}")
    return " ".join(msg.split())[:200]


def slate_lines(path: Path = ROOT.parent / "feed" / "slate.json") -> pd.DataFrame | None:
    """Today's NBA spreads and totals from the game feed, so props cost no extra Odds API credits."""
    try:
        g = pd.DataFrame([x for x in json.loads(path.read_text())["games"] if x.get("sport") == "NBA"])
        return g[["home", "away", "spread_home", "total"]].dropna() if len(g) else None
    except Exception as e:
        print("game lines unavailable:", _clean(e))
        return None


def _price(key: str, get, today) -> dict:
    """Everything build() publishes about today's lines. Raises on failure; build() turns that into a note."""
    booster, meta = load_model()
    DIAG.clear()
    payload: dict = {"diag": DIAG}
    logs = espn_season_logs(today=today, get=get)
    if logs.empty:
        raise RuntimeError("no box scores this season from ESPN")
    events, calls = fetch_prop_lines(key, get=get)
    games = slate_lines()                        # the feed already paid for today's spreads and totals
    res = price_today(events, logs, games, booster, meta, today=today)
    bt = meta["backtest"]
    payload.update({"games": res["games"], "unmatched": res["unmatched"], "credits_used": calls,
                    "model": {"version": meta["version"], "trained_through": meta["trained_through"],
                              "backtest": {k: bt[k] for k in ("n", "mae_model", "mae_last10", "logloss_model", "logloss_last10", "logloss_coinflip")}}})
    if not events:
        payload["note"] = "No NBA games with points lines in the next 30 hours."
    return payload
