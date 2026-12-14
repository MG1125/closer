"""Live data: moneylines from The Odds API (many books, so we can line shop)
and current-season results from ESPN's public scoreboard JSON.

NOTE: written against the documented response shapes but not yet exercised
against the live endpoints from this build environment. Run
`python -m closer.cli live --dry-run` on your Mac first and check the output.
"""
from __future__ import annotations

import json
from pathlib import Path
import os
import urllib.parse
import urllib.request
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import odds
from .data import NBA_ABBR, NFL_FRANCHISE

ODDS_API = "https://api.the-odds-api.com/v4/sports/{key}/odds/"
SPORT_KEYS = {"NFL": "americanfootball_nfl", "NBA": "basketball_nba"}
ESPN = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?dates={ymd}"
ESPN_PATH = {"NFL": "football/nfl", "NBA": "basketball/nba"}

NFL_FULL = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL", "Buffalo Bills": "BUF",
    "Carolina Panthers": "CAR", "Chicago Bears": "CHI", "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE",
    "Dallas Cowboys": "DAL", "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX", "Kansas City Chiefs": "KC",
    "Los Angeles Rams": "LA", "Los Angeles Chargers": "LAC", "Las Vegas Raiders": "LV", "Miami Dolphins": "MIA",
    "Minnesota Vikings": "MIN", "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT", "Seattle Seahawks": "SEA",
    "San Francisco 49ers": "SF", "Tampa Bay Buccaneers": "TB", "Tennessee Titans": "TEN",
    "Washington Commanders": "WAS",
}
FULL_TO_ABBR = {"NFL": NFL_FULL, "NBA": NBA_ABBR}
ESPN_FIX = {
    "NFL": {"WSH": "WAS", "LAR": "LA"} | NFL_FRANCHISE,
    "NBA": {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "BRK": "BKN"},
}


def _get(url: str) -> object:
    import ssl
    try:                                   # python.org builds on macOS ship without root certificates
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": "closer/0.1"})
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
        return json.loads(r.read())


def fetch_odds(sport: str, api_key: str | None = None, regions: str = "us") -> pd.DataFrame:
    """One row per game: consensus no-vig probability plus the best price per side across books."""
    key = api_key or os.environ["ODDS_API_KEY"]
    q = urllib.parse.urlencode({"apiKey": key, "regions": regions, "markets": "h2h,spreads,totals", "oddsFormat": "american"})
    events = _get(ODDS_API.format(key=SPORT_KEYS[sport]) + "?" + q)
    names = FULL_TO_ABBR[sport]
    rows = []
    for ev in events:
        home, away = ev["home_team"], ev["away_team"]
        per_book, spreads, totals = [], [], []
        for bk in ev.get("bookmakers", []):
            mk = {m["key"]: m for m in bk.get("markets", [])}
            if "h2h" in mk:
                px = {o["name"]: o["price"] for o in mk["h2h"]["outcomes"]}
                if home in px and away in px:
                    per_book.append((bk["title"], px[home], px[away]))
            if "spreads" in mk:
                o = {x["name"]: x for x in mk["spreads"]["outcomes"]}
                if home in o and away in o and "point" in o[home]:
                    spreads.append((-float(o[home]["point"]), o[home]["price"], o[away]["price"]))
            if "totals" in mk:
                ov = next((x for x in mk["totals"]["outcomes"] if x["name"] == "Over" and "point" in x), None)
                if ov:
                    totals.append(float(ov["point"]))
        if not per_book:
            continue
        mh = np.array([b[1] for b in per_book], float)
        ma = np.array([b[2] for b in per_book], float)
        fair = odds.devig_shin(mh, ma)                    # each book's no-vig view
        bh, ba = int(np.argmax(odds.american_to_decimal(mh))), int(np.argmax(odds.american_to_decimal(ma)))
        rows.append({
            "start": ev["commence_time"], "home": names.get(home, home), "away": names.get(away, away),
            "p_consensus": float(np.median(fair)), "books": len(per_book),
            "best_home": int(mh[bh]), "best_home_book": per_book[bh][0],
            "best_away": int(ma[ba]), "best_away_book": per_book[ba][0],
            "best_overround": float(odds.overround(mh[bh], ma[ba])),
            **_consensus_spread(spreads),
            "total": float(np.median(totals)) if totals else np.nan,
        })
    return pd.DataFrame(rows)


def _consensus_spread(spreads: list[tuple[float, int, int]]) -> dict:
    """Most common home spread across books (positive = home favored) and its median juice."""
    if not spreads:
        return {"spread_home": np.nan, "spread_odds_home": np.nan, "spread_odds_away": np.nan}
    pts = pd.Series([s[0] for s in spreads])
    line = float(pts.mode().iloc[0])
    at = [s for s in spreads if s[0] == line]
    return {"spread_home": line, "spread_odds_home": float(np.median([s[1] for s in at])),
            "spread_odds_away": float(np.median([s[2] for s in at]))}


def fetch_results(sport: str, start: date, end: date) -> pd.DataFrame:
    """Final scores between two dates (inclusive) from ESPN's scoreboard."""
    fix = ESPN_FIX[sport]
    cache = Path(__file__).resolve().parents[1] / "data" / "cache"
    out, d = [], start
    while d <= end:
        ymd = d.strftime("%Y%m%d")
        hit = cache / f"espn_{sport}_{ymd}.json"
        if hit.exists():                      # days more than two back are final: fetched once, kept
            js = json.loads(hit.read_text())
        else:
            js = _get(ESPN.format(path=ESPN_PATH[sport], ymd=ymd))
            if d < date.today() - timedelta(days=1):
                cache.mkdir(parents=True, exist_ok=True)
                hit.write_text(json.dumps(js))
        for ev in js.get("events", []):
            # ESPN season types: 1 preseason, 2 regular, 3 postseason, 5 play-in. Skip preseason/offseason.
            if ev.get("season", {}).get("type", 2) not in (2, 3, 5):
                continue
            comp = ev["competitions"][0]
            if not comp["status"]["type"]["completed"]:
                continue
            side = {c["homeAway"]: c for c in comp["competitors"]}
            ab = lambda c: fix.get(c["team"]["abbreviation"], c["team"]["abbreviation"])
            out.append({"date": pd.Timestamp(ev["date"]).tz_convert("America/New_York").normalize().tz_localize(None),
                        "home": ab(side["home"]), "away": ab(side["away"]),
                        "home_score": float(side["home"]["score"]), "away_score": float(side["away"]["score"]),
                        "neutral": int(comp.get("neutralSite", False))})
        d += timedelta(days=1)
    return pd.DataFrame(out)


def season_of(sport: str, d: pd.Timestamp) -> int:
    """NFL seasons are labeled by start year, NBA seasons by end year."""
    if sport == "NFL":
        return d.year if d.month >= 8 else d.year - 1
    return d.year + 1 if d.month >= 8 else d.year


def augment(g: pd.DataFrame, sport: str, api_key: str | None = None, today: date | None = None,
            results: pd.DataFrame | None = None, lines: pd.DataFrame | None = None) -> pd.DataFrame:
    """Append current-season results the history file lacks, then replace upcoming
    games with live best prices and consensus no-vig probabilities.

    `results` / `lines` can be passed in (tests, cached pulls); otherwise fetched.
    """
    today = today or date.today()
    last = g.loc[g.played, "date"].max().date()
    if results is None and last < today - timedelta(days=1):
        results = fetch_results(sport, last + timedelta(days=1), today - timedelta(days=1))
    if results is not None and len(results):
        teams = set(g.home) | set(g.away)
        results = results[results.home.isin(teams) & results.away.isin(teams)]   # drops All-Star and exhibitions
        r = results.copy()
        r["sport"] = sport
        r["season"] = [season_of(sport, d) for d in r.date]
        r["game_id"] = r.date.dt.strftime("%Y%m%d") + "_" + r.away + "_" + r.home
        r["playoff"] = 0
        for c in ("ml_home", "ml_away", "spread_home", "total", "home_qb", "away_qb", "spread_odds_home", "spread_odds_away"):
            r[c] = np.nan
        known = set(zip(g.date, g.home, g.away))
        r = r[[(d, h, a) not in known for d, h, a in zip(r.date, r.home, r.away)]]
        # A history row that was "upcoming" may now be final: fill its score instead of duplicating.
        g = g.copy()
        key = g.set_index(["date", "home", "away"]).index
        for row in results.itertuples():
            hit = key.get_indexer([(row.date, row.home, row.away)])[0]
            if hit >= 0 and not g.at[hit, "played"]:
                g.loc[hit, ["home_score", "away_score"]] = [row.home_score, row.away_score]
        g = pd.concat([g, r], ignore_index=True)

    if lines is None:
        lines = fetch_odds(sport, api_key)
    if len(lines):
        L = lines.copy()
        L["date"] = pd.to_datetime(L.start, utc=True).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
        L = L[L.date.dt.date >= today]
        g = g[~(~g.played.fillna(False).astype(bool) & g.date.ge(pd.Timestamp(today)))].copy()   # live lines win
        up = pd.DataFrame({
            "game_id": L.date.dt.strftime("%Y%m%d") + "_" + L.away + "_" + L.home, "sport": sport,
            "season": [season_of(sport, d) for d in L.date], "date": L.date, "home": L.home, "away": L.away,
            "home_score": np.nan, "away_score": np.nan, "ml_home": L.best_home, "ml_away": L.best_away,
            "spread_home": L.get("spread_home", np.nan), "total": L.get("total", np.nan), "neutral": 0, "playoff": 0,
            "home_qb": None, "away_qb": None,
            "spread_odds_home": L.get("spread_odds_home", np.nan), "spread_odds_away": L.get("spread_odds_away", np.nan),
            "p_consensus": L.p_consensus, "book_home": L.best_home_book, "book_away": L.best_away_book,
        })
        g = pd.concat([g, up], ignore_index=True)

    g = g.sort_values(["date", "game_id"]).reset_index(drop=True)
    g["played"] = g.home_score.notna() & g.away_score.notna()
    g["home_win"] = np.where(g.played, (g.home_score > g.away_score).astype(float), np.nan)
    g.loc[g.played & (g.home_score == g.away_score), "home_win"] = 0.5
    g["margin"] = g.home_score - g.away_score
    return g
