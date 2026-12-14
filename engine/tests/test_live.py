"""Live clients tested against fixtures shaped like each API's documented response."""
from datetime import date

import numpy as np
import pandas as pd

from closer import data, features, live
from closer.ratings import KALMAN_INIT

ODDS_FIXTURE = [{
    "id": "e1", "sport_key": "basketball_nba", "commence_time": "2026-12-03T00:30:00Z",
    "home_team": "Boston Celtics", "away_team": "New York Knicks",
    "bookmakers": [
        {"key": "dk", "title": "DraftKings", "markets": [
            {"key": "h2h", "outcomes": [{"name": "Boston Celtics", "price": -180}, {"name": "New York Knicks", "price": 150}]},
            {"key": "spreads", "outcomes": [{"name": "Boston Celtics", "price": -108, "point": -4.5},
                                            {"name": "New York Knicks", "price": -112, "point": 4.5}]},
            {"key": "totals", "outcomes": [{"name": "Over", "price": -110, "point": 221.5},
                                           {"name": "Under", "price": -110, "point": 221.5}]}]},
        {"key": "fd", "title": "FanDuel", "markets": [{"key": "h2h", "outcomes": [
            {"name": "Boston Celtics", "price": -170}, {"name": "New York Knicks", "price": 155}]}]},
        {"key": "mgm", "title": "BetMGM", "markets": [{"key": "h2h", "outcomes": [
            {"name": "Boston Celtics", "price": -190}, {"name": "New York Knicks", "price": 160}]}]},
    ],
}]

ESPN_FIXTURE = {"events": [{
    "date": "2026-12-02T00:00Z",
    "competitions": [{"status": {"type": {"completed": True}}, "neutralSite": False, "competitors": [
        {"homeAway": "home", "score": "112", "team": {"abbreviation": "GS"}},
        {"homeAway": "away", "score": "104", "team": {"abbreviation": "NY"}},
    ]}],
}]}


def test_fetch_odds_takes_best_price_and_consensus(monkeypatch):
    monkeypatch.setattr(live, "_get", lambda url: ODDS_FIXTURE)
    df = live.fetch_odds("NBA", api_key="test")
    row = df.iloc[0]
    assert (row.home, row.away) == ("BOS", "NYK")
    assert row.best_home == -170 and row.best_home_book == "FanDuel"
    assert row.best_away == 160 and row.best_away_book == "BetMGM"
    assert 0.55 < row.p_consensus < 0.65
    assert row.books == 3
    assert row.best_overround < 0.03     # shopping cuts the vig below any single book's
    assert (row.spread_home, row.spread_odds_home, row.total) == (4.5, -108, 221.5)   # +4.5 = home favored


def test_fetch_results_maps_espn_abbreviations(monkeypatch):
    monkeypatch.setattr(live, "_get", lambda url: ESPN_FIXTURE)
    df = live.fetch_results("NBA", date(2026, 12, 1), date(2026, 12, 1))
    r = df.iloc[0]
    assert (r.home, r.away, r.home_score, r.away_score) == ("GSW", "NYK", 112.0, 104.0)
    assert r.date == pd.Timestamp("2026-12-01")    # 00:00Z is Dec 1 evening in New York


def test_augment_appends_results_and_live_lines():
    g = data.load("NBA")
    res = pd.DataFrame([{"date": pd.Timestamp("2026-11-30"), "home": "GSW", "away": "NYK",
                         "home_score": 112.0, "away_score": 104.0, "neutral": 0}])
    lines = pd.DataFrame([{"start": "2026-12-03T00:30:00Z", "home": "BOS", "away": "NYK", "p_consensus": 0.6,
                           "books": 3, "best_home": -170, "best_home_book": "FanDuel", "best_away": 160,
                           "best_away_book": "BetMGM", "best_overround": 0.02}])
    out = live.augment(g, "NBA", today=date(2026, 12, 2), results=res, lines=lines)
    assert len(out) == len(g) + 2
    new = out[out.date == pd.Timestamp("2026-11-30")].iloc[0]
    assert new.season == 2027 and new.played and new.home_win == 1.0
    up = out[~out.played].iloc[-1]
    assert (up.home, up.ml_home, up.p_consensus) == ("BOS", -170, 0.6)

    F = features.build(out, "NBA", KALMAN_INIT["NBA"])
    row = F[~F.played].iloc[-1]
    assert row.p_mkt == 0.6                       # market view = consensus, not the best price
    assert np.isfinite(row.k_mu) and row.rest_home >= 1


def test_spread_diffusion_prices_moneyline_sensibly():
    from closer.diffusion import SpreadDiffusion
    g = data.load("NFL")
    tr = g[g.played & g.spread_home.notna() & (g.season <= 2014)]
    d = SpreadDiffusion("NFL").fit(tr)
    assert d.params.fields[3] > d.params.fields[5 if 5 in d.params.fields else 8]   # 3 is a key number
    probe = pd.DataFrame({"spread_home": [0.0, 3.0, 7.0, -3.0], "total": [44.0] * 4,
                          "spread_odds_home": [-110] * 4, "spread_odds_away": [-110] * 4})
    p = d.predict(probe)
    assert abs(p[0] - 0.5) < 0.01                     # pick'em
    assert 0.55 < p[1] < 0.65 and p[2] > p[1]         # favorites, monotone
    assert abs(p[1] + p[3] - 1) < 0.01                # symmetric
