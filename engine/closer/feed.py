"""Build the JSON feed the app reads: slate.json (upcoming games, picks,
ratings) and health.json (backtest metrics). Static files, so they can be
hosted anywhere: GitHub Pages, iCloud Drive, or `python -m http.server`."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import __version__, backtest, data, live, models, odds
from .features import feature_cols
from .ratings import KalmanParams, KalmanRatings
from .staking import StakePolicy, choose_side, kelly_stake

FEED = Path(__file__).resolve().parents[2] / "feed"

NFL_NAMES = {
    "ARI": "Cardinals", "ATL": "Falcons", "BAL": "Ravens", "BUF": "Bills", "CAR": "Panthers", "CHI": "Bears",
    "CIN": "Bengals", "CLE": "Browns", "DAL": "Cowboys", "DEN": "Broncos", "DET": "Lions", "GB": "Packers",
    "HOU": "Texans", "IND": "Colts", "JAX": "Jaguars", "KC": "Chiefs", "LA": "Rams", "LAC": "Chargers",
    "LV": "Raiders", "MIA": "Dolphins", "MIN": "Vikings", "NE": "Patriots", "NO": "Saints", "NYG": "Giants",
    "NYJ": "Jets", "PHI": "Eagles", "PIT": "Steelers", "SEA": "Seahawks", "SF": "49ers", "TB": "Buccaneers",
    "TEN": "Titans", "WAS": "Commanders",
}
NBA_NAMES = {
    "ATL": "Hawks", "BOS": "Celtics", "BKN": "Nets", "CHA": "Hornets", "CHI": "Bulls", "CLE": "Cavaliers",
    "DAL": "Mavericks", "DEN": "Nuggets", "DET": "Pistons", "GSW": "Warriors", "HOU": "Rockets", "IND": "Pacers",
    "LAC": "Clippers", "LAL": "Lakers", "MEM": "Grizzlies", "MIA": "Heat", "MIL": "Bucks", "MIN": "Timberwolves",
    "NOP": "Pelicans", "NYK": "Knicks", "OKC": "Thunder", "ORL": "Magic", "PHI": "76ers", "PHX": "Suns",
    "POR": "Trail Blazers", "SAC": "Kings", "SAS": "Spurs", "TOR": "Raptors", "UTA": "Jazz", "WAS": "Wizards",
}
NAMES = {"NFL": NFL_NAMES, "NBA": NBA_NAMES}


def _r(x, n=4):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), n)


def _drivers(row, sport) -> list[dict]:
    d = [{"label": "Rating gap", "value": f"{row.k_mu:+.1f} pts", "detail": f"±{row.k_sd:.1f} uncertainty"}]
    gap = getattr(row, "p_spread", np.nan) - row.p_mkt
    if np.isfinite(gap) and abs(gap) >= 0.02:
        side = "home" if gap > 0 else "away"
        d.append({"label": "Spread vs moneyline", "value": f"{abs(gap):.1%} toward {side}",
                  "detail": "the spread market prices this side higher than the moneyline does"})
    if abs(row.rest_diff) >= 1:
        side = "home" if row.rest_diff > 0 else "away"
        n = abs(row.rest_diff)
        d.append({"label": "Rest", "value": f"+{n:.0f} {'day' if n == 1 else 'days'} {side}", "detail": ""})
    if abs(row.form_diff) >= 2:
        d.append({"label": "Form vs rating", "value": f"{row.form_diff:+.1f} pts", "detail": "recent games beyond rating"})
    if sport == "NBA":
        for s in ("home", "away"):
            if getattr(row, f"b2b_{s}") == 1:
                d.append({"label": "Back to back", "value": s.title(), "detail": ""})
    else:
        for s in ("home", "away"):
            if getattr(row, f"qb_new_{s}") == 1:
                d.append({"label": "QB change", "value": s.title(), "detail": "different starter than last game"})
    if row.neutral:
        d.append({"label": "Neutral site", "value": "Yes", "detail": ""})
    return d


def fit_production(F: pd.DataFrame, sport: str):
    tr = F[backtest.eligible(F)]
    return models.Stack().fit(tr), models.ResidualGBM(sport).fit(tr), models.SpreadImplied(sport).fit(tr)


def slate_games(F: pd.DataFrame, sport: str, stack, resid, spread, policy: StakePolicy, gametimes: pd.Series | None = None):
    today = pd.Timestamp(datetime.now(ZoneInfo("America/New_York")).date())
    up = F[~F.played & F.p_mkt.notna() & (F.date >= today)].copy()
    if up.empty:
        return []
    up["p_model"] = stack.predict(up)
    up["p_challenger"] = resid.predict(up)
    up["p_fund"] = stack.k.predict(up)
    up["p_spread"] = spread.d.predict(up)          # NaN when the game has no spread yet
    side, price, p_side, ev = choose_side(up.p_model.to_numpy(), up.ml_home.to_numpy(), up.ml_away.to_numpy(), policy)
    frac = np.where(side != 0, kelly_stake(p_side, np.where(side != 0, price, 100), policy), 0.0)
    ev_h = np.asarray(odds.ev_per_unit(up.p_model, up.ml_home))
    ev_a = np.asarray(odds.ev_per_unit(1 - up.p_model, up.ml_away))
    games = []
    for i, row in enumerate(up.itertuples()):
        start = row.date.strftime("%Y-%m-%d")
        if gametimes is not None and isinstance(gametimes.get(row.game_id), str):
            hh, mm = map(int, gametimes[row.game_id].split(":"))   # nflverse kickoff times are US Eastern
            start = datetime(row.date.year, row.date.month, row.date.day, hh, mm, tzinfo=ZoneInfo("America/New_York")).isoformat()
        games.append({
            "id": row.game_id, "sport": sport, "start": start, "season": int(row.season),
            "home": {"abbr": row.home, "name": NAMES[sport].get(row.home, row.home)},
            "away": {"abbr": row.away, "name": NAMES[sport].get(row.away, row.away)},
            "ml_home": int(row.ml_home), "ml_away": int(row.ml_away),
            "book": f"{row.book_away} · {row.book_home}" if isinstance(getattr(row, "book_home", None), str) else "Consensus",
            "spread_home": _r(row.spread_home, 1),
            "p_market_home": _r(row.p_mkt), "p_model_home": _r(row.p_model), "p_challenger_home": _r(row.p_challenger),
            "p_fundamentals_home": _r(row.p_fund),
            "p_spread_home": _r(row.p_spread),
            "total": _r(row.total, 1),
            "fair_ml_home": int(np.round(odds.prob_to_american(row.p_model))),
            "fair_ml_away": int(np.round(odds.prob_to_american(1 - row.p_model))),
            "ev_home": _r(ev_h[i]), "ev_away": _r(ev_a[i]),
            "pick": None if side[i] == 0 else {"side": "home" if side[i] == 1 else "away", "price": int(price[i]),
                                               "ev": _r(ev[i]), "kelly_fraction": _r(frac[i])},
            "drivers": _drivers(row, sport),
        })
    return sorted(games, key=lambda g: g["start"])


def ratings_table(F: pd.DataFrame, sport: str, kp: KalmanParams):
    played = F[F.played]
    _, state, hfa = KalmanRatings(kp).run(played, return_state=True)
    cur = set(played[played.season == played.season.max()].home)
    state = state[state.team.isin(cur)]
    return {"as_of": played.date.max().strftime("%Y-%m-%d"), "home_edge_pts": round(hfa["hfa"], 2),
            "teams": [{"abbr": t.team, "name": NAMES[sport].get(t.team, t.team), "rating": round(t.rating, 2),
                       "sd": round(t.sd, 2)} for t in state.itertuples()]}


def health_entry(rep: dict, P: pd.DataFrame, policy: StakePolicy) -> dict:
    prod = rep["models"]["stack"]
    curve = prod["betting"]["curve"]
    step = max(1, len(curve) // 160)
    return {
        "games": rep["games"], "seasons": rep["seasons"], "avg_overround": _r(rep["avg_overround"]),
        "production_model": "stack",
        "models": [{"name": n, "log_loss": _r(r["log_loss"]), "delta_vs_market": _r(r["delta_vs_market"], 5),
                    "delta_lo": _r(r["delta_lo"], 5), "delta_hi": _r(r["delta_hi"], 5), "brier": _r(r["brier"]),
                    "ece": _r(r["ece"]), "auc": _r(r["auc"]),
                    "bets": r.get("betting", {}).get("bets"), "roi": _r(r.get("betting", {}).get("roi")),
                    "roi_lo": _r(r.get("betting", {}).get("roi_lo")), "roi_hi": _r(r.get("betting", {}).get("roi_hi"))}
                   for n, r in rep["models"].items()],
        "calibration": prod["calibration"],
        "by_season": prod["by_season"],
        "bankroll": [{"date": d, "value": v} for d, v in curve[::step]],
        "stack_weights": rep["stack_weights"],
        "diffusion": _diffusion_summary(rep),
        "vig_sensitivity": [
            {"label": "Close" if v["overround"] == "actual" else ("No vig" if v["overround"] == 0 else f"{v['overround']:.0%}"),
             "bets": v["bets"], "roi": _r(v["roi"]), "roi_lo": _r(v["roi_lo"]), "roi_hi": _r(v["roi_hi"])}
            for v in backtest.vig_sensitivity(P, "stack", policy)],
    }


def _diffusion_summary(rep: dict) -> dict | None:
    dp = rep.get("diffusion_params") or []
    if not dp:
        return None
    last = dp[-1]
    return {"sigma0": _r(last["sigma0"], 2), "gamma": _r(last["gamma"], 3),
            "gamma_by_season": [{"season": d["season"], "gamma": _r(d["gamma"], 3)} for d in dp],
            "fields": [{"margin": int(k), "weight": _r(float(np.exp(v)), 3)} for k, v in sorted(last["fields"].items())]}


def write_web_data(slate: dict, health: dict, web: Path) -> None:
    """The web app reads its data from a plain script, so it also works opened from Finder."""
    if web.is_dir():
        payload = json.dumps({"slate": slate, "health": health}, separators=(",", ":"))
        (web / "data.js").write_text("window.CLOSER_DATA = " + payload + ";\n")


def build(sports=("NFL", "NBA"), policy: StakePolicy | None = None, out: Path = FEED, nfl_gametimes=True,
          use_live: bool = False) -> dict:
    policy = policy or StakePolicy()
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    slate = {"generated_at": now, "engine_version": __version__, "production_model": "stack",
             "policy": {"min_ev": policy.min_ev, "kelly_mult": policy.kelly_mult, "max_frac": policy.max_frac},
             "games": [], "ratings": {}}
    health = {"generated_at": now, "engine_version": __version__, "sports": {}}
    for sport in sports:
        rep = backtest.run(sport, policy)
        g = data.load(sport)
        if use_live:
            try:
                g = live.augment(g, sport)
            except Exception as e:   # never ship an empty feed because one API hiccuped
                print(f"[{sport}] live data unavailable, using history only: {e}")
        F, kp = backtest.prepare(sport, KalmanParams(**rep["kalman_params"]), games=g)
        P = pd.read_parquet(backtest.OUT / f"predictions_{sport.lower()}.parquet")
        stack, resid, spread = fit_production(F, sport)
        gt = None
        if sport == "NFL" and nfl_gametimes:
            raw = pd.read_csv(backtest.data.RAW / "nfl_games.csv", usecols=["game_id", "gametime"])
            gt = raw.set_index("game_id").gametime
        slate["games"] += slate_games(F, sport, stack, resid, spread, policy, gt)
        slate["ratings"][sport] = ratings_table(F, sport, kp)
        health["sports"][sport] = health_entry(rep, P, policy)
    (out / "slate.json").write_text(json.dumps(slate, indent=1))
    (out / "health.json").write_text(json.dumps(health, indent=1))
    write_web_data(slate, health, out.parent / "web")
    return {"slate": slate, "health": health}
