"""Load historical sources into one canonical game table.

Canonical columns (one row per game):
    game_id, sport, season, date, home, away, home_score, away_score,
    ml_home, ml_away, spread_home, total, neutral, playoff,
    home_qb, away_qb (NFL only, else None)

spread_home is positive when the home team is favored (points).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
SOURCES = {
    "nfl_games.csv": "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv",
    "nba_odds.sqlite": "https://raw.githubusercontent.com/kyleskom/NBA-Machine-Learning-Sports-Betting/master/Data/OddsData.sqlite",
}

CANON = [
    "game_id", "sport", "season", "date", "home", "away", "home_score", "away_score",
    "ml_home", "ml_away", "spread_home", "total", "neutral", "playoff", "home_qb", "away_qb",
    "spread_odds_home", "spread_odds_away",
]

# ---------------------------------------------------------------- NFL
NFL_FRANCHISE = {"OAK": "LV", "SD": "LAC", "STL": "LA"}


def load_nfl(path: Path | None = None, first_season: int = 2007) -> pd.DataFrame:
    g = pd.read_csv(path or RAW / "nfl_games.csv", low_memory=False)
    g = g[g.season >= first_season].copy()
    out = pd.DataFrame({
        "game_id": g.game_id,
        "sport": "NFL",
        "season": g.season.astype(int),
        "date": pd.to_datetime(g.gameday),
        "home": g.home_team.replace(NFL_FRANCHISE),
        "away": g.away_team.replace(NFL_FRANCHISE),
        "home_score": g.home_score,
        "away_score": g.away_score,
        "ml_home": g.home_moneyline,
        "ml_away": g.away_moneyline,
        "spread_home": g.spread_line,          # nflverse: positive = home favored
        "total": g.total_line,
        "neutral": (g.location == "Neutral").astype(int),
        "playoff": (g.game_type != "REG").astype(int),
        "home_qb": g.home_qb_id,
        "away_qb": g.away_qb_id,
        "spread_odds_home": g.home_spread_odds,
        "spread_odds_away": g.away_spread_odds,
    })
    return _finish(out)


# ---------------------------------------------------------------- NBA
NBA_ABBR = {
    "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN", "New Jersey Nets": "BKN",
    "Charlotte Bobcats": "CHA", "Charlotte Hornets": "CHA", "Chicago Bulls": "CHI",
    "Cleveland Cavaliers": "CLE", "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN",
    "Detroit Pistons": "DET", "Golden State Warriors": "GSW", "Houston Rockets": "HOU",
    "Indiana Pacers": "IND", "LA Clippers": "LAC", "Los Angeles Clippers": "LAC",
    "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM", "Miami Heat": "MIA",
    "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN", "New Orleans Pelicans": "NOP",
    "New Orleans Hornets": "NOP", "New York Knicks": "NYK", "Oklahoma City Thunder": "OKC",
    "Seattle SuperSonics": "OKC", "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI",
    "Phoenix Suns": "PHX", "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC",
    "San Antonio Spurs": "SAS", "Toronto Raptors": "TOR", "Utah Jazz": "UTA",
    "Washington Wizards": "WAS",
}


def _nba_tables(con: sqlite3.Connection) -> list[tuple[int, str]]:
    """Pick the cleanest table per season. Returns (season_end_year, table)."""
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    picks = []
    for start in range(2007, 2030):
        tag = f"{start}-{str(start + 1)[-2:]}"
        for cand in (tag, f"odds_{tag}_new", f"odds_{tag}"):
            if cand in names and cand != "odds_2023-24_new":   # that copy has truncated rows
                picks.append((start + 1, cand))
                break
    return picks


def _flag_nba_playoffs(df: pd.DataFrame) -> pd.Series:
    """A game is a playoff game if the same pair meets 4+ times within +/-16 days.

    Regular-season pairs never do; every playoff series has at least 4 games.
    """
    pair = np.where(df.home < df.away, df.home + "|" + df.away, df.away + "|" + df.home)
    d = df.assign(pair=pair, t=df.date.values.astype("datetime64[D]").astype(np.int64))
    flag = np.zeros(len(d), dtype=int)
    for _, grp in d.groupby(["season", "pair"]):
        if len(grp) < 4:
            continue
        t = grp.t.to_numpy()
        cnt = np.array([((t >= x - 16) & (t <= x + 16)).sum() for x in t])
        flag[d.index.get_indexer(grp.index[cnt >= 4])] = 1
    return pd.Series(flag, index=df.index)


def load_nba(path: Path | None = None) -> pd.DataFrame:
    con = sqlite3.connect(path or RAW / "nba_odds.sqlite")
    frames = []
    for season, table in _nba_tables(con):
        t = pd.read_sql(f'select * from "{table}"', con)
        t["season"] = season
        frames.append(t)
    con.close()
    t = pd.concat(frames, ignore_index=True)
    t["date"] = pd.to_datetime(t.Date, errors="coerce")
    t = t[t.date.notna()]
    margin = t.Win_Margin.astype(float)          # home minus away
    pts = t.Points.astype(float)
    out = pd.DataFrame({
        "sport": "NBA",
        "season": t.season.astype(int),
        "date": t.date,
        "home": t.Home.map(NBA_ABBR),
        "away": t.Away.map(NBA_ABBR),
        "home_score": (pts + margin) / 2,
        "away_score": (pts - margin) / 2,
        "ml_home": pd.to_numeric(t.ML_Home, errors="coerce"),
        "ml_away": pd.to_numeric(t.ML_Away, errors="coerce"),
        "spread_home": pd.to_numeric(t.Spread, errors="coerce"),   # positive = home favored
        "total": pd.to_numeric(t.OU, errors="coerce"),
        "neutral": 0,
        "playoff": 0,
        "home_qb": None,
        "away_qb": None,
        "spread_odds_home": np.nan,
        "spread_odds_away": np.nan,
    })
    out = out[out.home.notna() & out.away.notna()]
    # Through 2021-22 the source stores |spread|; sign it from the moneyline favorite.
    fav_home = np.where(out.ml_home.notna() & out.ml_away.notna(), out.ml_home < out.ml_away, out.spread_home > 0)
    out["spread_home"] = np.where(fav_home, 1, -1) * out.spread_home.abs()
    # Drop rows that cannot be real NBA results (ties, missing, partial scrapes).
    bad = (out.home_score == out.away_score) | (out.home_score < 50) | (out.away_score < 50)
    out = out[~bad].drop_duplicates(["date", "home", "away"]).reset_index(drop=True)
    out["playoff"] = _flag_nba_playoffs(out)
    out["game_id"] = (out.date.dt.strftime("%Y%m%d") + "_" + out.away + "_" + out.home)
    return _finish(out)


# ---------------------------------------------------------------- shared
def _finish(df: pd.DataFrame) -> pd.DataFrame:
    df = df[CANON].copy()
    for c in ("ml_home", "ml_away"):
        # Moneylines between -100 and +100 are malformed (American odds skip that range).
        df.loc[df[c].abs() < 100, c] = np.nan
    df = df.sort_values(["date", "game_id"]).reset_index(drop=True)
    df["played"] = df.home_score.notna() & df.away_score.notna()
    df["home_win"] = np.where(df.played, (df.home_score > df.away_score).astype(float), np.nan)
    df.loc[df.played & (df.home_score == df.away_score), "home_win"] = 0.5   # NFL ties
    df["margin"] = df.home_score - df.away_score
    return df


def load(sport: str) -> pd.DataFrame:
    sport = sport.upper()
    if sport == "NFL":
        return load_nfl()
    if sport == "NBA":
        return load_nba()
    raise ValueError(sport)
