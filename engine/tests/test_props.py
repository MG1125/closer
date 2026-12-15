"""Player points props: parsing, the distribution, no lookahead, and pricing end to end on fixtures."""
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from closer import props


def _athlete(pid, name, starter, stats, dnp=False):
    return {"athlete": {"id": pid, "displayName": name}, "starter": starter, "didNotPlay": dnp,
            "stats": [] if dnp else stats}


NAMES = ["MIN", "FG", "3PT", "FT", "OREB", "DREB", "REB", "AST", "STL", "BLK", "TO", "PF", "+/-", "PTS"]
KEYS = ["minutes", "fieldGoalsMade-fieldGoalsAttempted", "threePointFieldGoalsMade-threePointFieldGoalsAttempted",
        "freeThrowsMade-freeThrowsAttempted", "offensiveRebounds", "defensiveRebounds", "rebounds", "assists",
        "steals", "blocks", "turnovers", "fouls", "plusMinus", "points"]


def summary(home="BOS", away="NY", pts=(28, 12), mins=("36", "24")):
    def team(abbr, base):
        return {"team": {"abbreviation": abbr}, "statistics": [{
            "names": NAMES, "keys": KEYS,
            "athletes": [
                _athlete(f"{abbr}1", f"{abbr} Star", True, [mins[0], "10-21", "3-9", "5-6", "1", "8", "9", "4", "1", "0", "2", "2", "+11", str(pts[0])]),
                _athlete(f"{abbr}2", f"{abbr} Bench", False, [mins[1], "5-9", "1-3", "1-2", "0", "3", "3", "1", "0", "0", "1", "2", "-3", str(pts[1])]),
                _athlete(f"{abbr}3", f"{abbr} Rested", False, [], dnp=True),
            ]}]}
    return {"boxscore": {"players": [team(away, 0), team(home, 1)]}}


def test_minutes_and_attempts():
    assert props._minutes("34:30") == pytest.approx(34.5)
    assert props._minutes("36") == 36.0
    assert props._minutes(None) == 0.0
    assert props._made_att("8-15") == 15.0


def test_parse_box_reads_stats_and_fixes_codes():
    rows = props.parse_box(summary(), pd.Timestamp("2026-12-01"), 2027, "401", "BOS", "NYK")
    df = pd.DataFrame(rows)
    assert set(df.team) == {"BOS", "NYK"}                     # ESPN's NY mapped to NYK
    star = df[df.player == "BOS Star"].iloc[0]
    assert star.minutes == 36 and star.points == 28 and star.fga == 21 and star.fta == 6 and star.fg3a == 9
    assert star.starter == 1 and star.home == 1 and star.opp == "NYK"
    rested = df[df.player == "NY Rested"].iloc[0]
    assert rested.played == 0 and rested.minutes == 0


def synthetic_logs(n_games=12, seed=0):
    """Two teams playing each other repeatedly; each player has a steady scoring rate."""
    rng = np.random.default_rng(seed)
    rows = []
    rates = {"A1": 0.75, "A2": 0.40, "A3": 0.30, "B1": 0.60, "B2": 0.45, "B3": 0.35}
    mins = {"A1": 35, "A2": 28, "A3": 20, "B1": 34, "B2": 30, "B3": 22}
    for k in range(n_games):
        d = pd.Timestamp("2026-10-22") + pd.Timedelta(days=2 * k)
        for team, opp, pre in (("BOS", "NYK", "A"), ("NYK", "BOS", "B")):
            for j in (1, 2, 3):
                pid = f"{pre}{j}"
                m = mins[pid] + rng.normal(0, 2)
                rows.append({"season": 2027, "date": d, "game_id": f"g{k}", "team": team, "opp": opp,
                             "home": int(team == "BOS"), "player_id": f"espn_{pid}", "player": f"Player {pid}",
                             "starter": int(j == 1), "minutes": m, "points": float(rng.poisson(rates[pid] * m)),
                             "fga": 10.0, "fta": 3.0, "fg3a": 3.0, "played": 1})
    return pd.DataFrame(rows)


def test_features_do_not_look_ahead():
    L = synthetic_logs()
    T = props.team_games(L)
    F1 = props.build_features(L, T)
    L2 = L.copy()
    last = L2.date == L2.date.max()
    L2.loc[last, "points"] += 50                               # change only the final game's results
    F2 = props.build_features(L2, props.team_games(L2))
    key = ["player_id", "game_id"]
    a = F1[F1.date == F1.date.max()].sort_values(key)[props.FEATURES].reset_index(drop=True)
    b = F2[F2.date == F2.date.max()].sort_values(key)[props.FEATURES].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)                        # the final game's own features are unchanged


def _shape():
    rng = np.random.default_rng(1)
    mu = rng.uniform(4, 32, 40000)
    y = rng.poisson(mu)
    return props.fit_shape(y, mu)


def test_prob_over_is_sane():
    shape = _shape()
    lo, _ = props.prob_over(25.0, 10.5, shape)
    hi, _ = props.prob_over(25.0, 40.5, shape)
    mid, push_half = props.prob_over(25.0, 24.5, shape)
    _, push_whole = props.prob_over(25.0, 25.0, shape)
    assert lo[0] > 0.98 and hi[0] < 0.02 and 0.45 < mid[0] < 0.65
    assert push_half[0] == 0 and 0.03 < push_whole[0] < 0.15
    # Monotone in the line.
    p = props.prob_over(np.full(20, 22.0), np.arange(10.5, 30.5), shape)[0]
    assert np.all(np.diff(p) <= 1e-9)


def test_shape_is_calibrated_on_its_own_kind_of_data():
    shape = _shape()
    rng = np.random.default_rng(2)
    mu = rng.uniform(6, 30, 20000)
    y = rng.poisson(mu)
    line = np.floor(mu) + 0.5
    p, _ = props.prob_over(mu, line, shape)
    assert abs(p.mean() - (y > line).mean()) < 0.015


EVENT = {
    "id": "ev1", "start": "2026-12-14T00:30:00Z", "home_team": "Boston Celtics", "away_team": "New York Knicks",
    "bookmakers": [
        {"key": "draftkings", "title": "DraftKings", "markets": [{"key": "player_points", "outcomes": [
            {"name": "Over", "description": "Player A1", "price": -115, "point": 25.5},
            {"name": "Under", "description": "Player A1", "price": -105, "point": 25.5},
            {"name": "Over", "description": "Player B1", "price": 100, "point": 20.5},
            {"name": "Under", "description": "Player B1", "price": -120, "point": 20.5}]}]},
        {"key": "fanduel", "title": "FanDuel", "markets": [{"key": "player_points", "outcomes": [
            {"name": "Over", "description": "Player A1", "price": -110, "point": 25.5},
            {"name": "Under", "description": "Player A1", "price": -110, "point": 25.5},
            {"name": "Over", "description": "Unknown Guy", "price": -110, "point": 9.5},
            {"name": "Under", "description": "Unknown Guy", "price": -110, "point": 9.5}]}]},
    ]}


def test_collect_and_summarize_lines():
    L = props.collect_lines(EVENT)
    assert L["Player A1"][25.5] == {"DraftKings": [-115, -105], "FanDuel": [-110, -110]}
    s = props.summarize_point(L["Player A1"][25.5])
    assert s["books"] == 2
    assert s["over"] == {"price": -110, "book": "FanDuel"} and s["under"] == {"price": -105, "book": "DraftKings"}
    assert 0.5 < s["p_over_mkt"] < 0.52


def test_norm_name():
    assert props.norm_name("Luka Dončić") == "luka doncic"
    assert props.norm_name("Jaren Jackson Jr.") == "jaren jackson"
    assert props.norm_name("Kelly Oubre Jr") == props.norm_name("Kelly Oubre")


@pytest.mark.skipif(not (props.ART / "props_nba_model.txt").exists(), reason="props model not trained")
def test_price_today_end_to_end():
    booster, meta = props.load_model()
    logs = synthetic_logs(n_games=14)
    today = date(2026, 11, 20)
    games = pd.DataFrame([{"home": "BOS", "away": "NYK", "spread_home": 4.5, "total": 228.5}])
    res = props.price_today([EVENT], logs, games, booster, meta, today=today)
    assert res["unmatched"] == ["Unknown Guy"]
    g = res["games"][0]
    assert (g["home"], g["away"]) == ("BOS", "NYK")
    names = {p["name"]: p for p in g["players"]}
    a1 = names["Player A1"]
    assert 20 < a1["proj"] < 33                                # ~0.75 points a minute over ~35 minutes
    line = a1["lines"][0]
    assert line["point"] == 25.5 and line["books"] == 2 and 0.05 < line["p_over_model"] < 0.95
    assert names["Player B1"]["team"] == "NYK" and names["Player B1"]["opp"] == "BOS"


def test_espn_season_logs_uses_cache_and_skips_unfinished(tmp_path, monkeypatch):
    monkeypatch.setattr(props, "CACHE", tmp_path)
    sb = {"events": [
        {"id": "401", "season": {"type": 2}, "competitions": [{"status": {"type": {"completed": True}}, "competitors": [
            {"homeAway": "home", "team": {"abbreviation": "BOS"}}, {"homeAway": "away", "team": {"abbreviation": "NY"}}]}]},
        {"id": "402", "season": {"type": 2}, "competitions": [{"status": {"type": {"completed": False}}, "competitors": [
            {"homeAway": "home", "team": {"abbreviation": "LAL"}}, {"homeAway": "away", "team": {"abbreviation": "GS"}}]}]},
        {"id": "403", "season": {"type": 1}, "competitions": [{"status": {"type": {"completed": True}}, "competitors": [
            {"homeAway": "home", "team": {"abbreviation": "MIA"}}, {"homeAway": "away", "team": {"abbreviation": "ORL"}}]}]},
    ]}
    calls = []

    def get(url):
        calls.append(url)
        if "summary" in url:
            return summary()
        return sb if "20261001" in url else {"events": []}

    today = date(2026, 10, 4)
    L = props.espn_season_logs(today=today, get=get, verbose=False)
    assert set(L.game_id) == {"espn_401"} and len(L) == 6
    n = len(calls)
    props.espn_season_logs(today=today, get=get, verbose=False)
    assert len(calls) == n + 1                                 # only yesterday's scoreboard is fetched again


def test_build_turns_a_failure_into_a_note_without_the_key(tmp_path, monkeypatch):
    monkeypatch.setattr(props, "CACHE", tmp_path / "cache")

    def get(url):
        raise RuntimeError("boom at " + url)

    if not (props.ART / "props_nba_model.txt").exists():
        pytest.skip("props model not trained")
    out = props.build(api_key="SECRETKEY123456789012", web=tmp_path, get=get, today=date(2026, 10, 3))
    assert "Props failed" in out["note"] and "SECRETKEY" not in out["note"]
    assert "SECRETKEY" not in (tmp_path / "props.js").read_text()
