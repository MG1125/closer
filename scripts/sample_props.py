"""A made up props payload for screenshots and layout checks (never shipped as web/props.js).

Real players and the real props model, priced as of a past date (March 2024) against invented book
lines around each player's recent average, with one line far from the model and one single-book line
so the warnings show. Usage: python scripts/sample_props.py > /tmp/props.json
"""
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from closer import props as P  # noqa: E402

DAY = date(2024, 3, 15)
GAMES = [("Milwaukee Bucks", "Boston Celtics", "MIL", "BOS"), ("Los Angeles Lakers", "Denver Nuggets", "LAL", "DEN")]
BOOKS = ["DraftKings", "FanDuel", "BetMGM", "Caesars"]


def am(x: int) -> int:
    """Shade around -110 into a real American price (-99 is written +101)."""
    return x if x <= -100 else 200 + x


def main():
    rng = np.random.default_rng(4)
    hist = P.load_history()
    logs = hist[(hist.season == 2024) & (hist.date < str(DAY))]
    booster, meta = P.load_model()
    now = datetime.now(timezone.utc)
    events = []
    for k, (away_full, home_full, away, home) in enumerate(GAMES):
        bms = {b: [] for b in BOOKS}
        for team in (away, home):
            t = logs[(logs.team == team) & (logs.played == 1)]
            recent = t[t.date >= t.date.max() - np.timedelta64(20, "D")]
            top = recent.groupby("player").minutes.mean().sort_values(ascending=False).head(5).index
            for j, name in enumerate(top):
                avg = t[t.player == name].tail(10).points.mean()
                line = float(np.floor(avg) + 0.5)
                n_books = 1 if (k, team, j) == (1, home, 4) else int(rng.integers(2, 5))
                for b in BOOKS[:n_books]:
                    shade = int(rng.integers(-12, 13))
                    pt = line + (8.0 if (k, team, j) == (0, away, 2) else 0.0)       # one line far from the model
                    bms[b] += [{"name": "Over", "description": name, "price": am(-110 + shade), "point": pt},
                               {"name": "Under", "description": name, "price": am(-110 - shade), "point": pt}]
                if j == 0:       # an alternate line at one book
                    bms["FanDuel"] += [{"name": "Over", "description": name, "price": 120, "point": line + 2},
                                       {"name": "Under", "description": name, "price": -150, "point": line + 2}]
        start = (now + timedelta(hours=6 + 2.5 * k)).replace(minute=0, second=0, microsecond=0)
        events.append({"id": f"sample{k}", "start": start.isoformat().replace("+00:00", "Z"), "home_team": home_full,
                       "away_team": away_full, "bookmakers": [{"key": b.lower(), "title": b, "markets": [
                           {"key": "player_points", "outcomes": o}]} for b, o in bms.items() if o]})
    import pandas as pd
    games = pd.DataFrame([{"home": "BOS", "away": "MIL", "spread_home": 7.5, "total": 234.5},
                          {"home": "DEN", "away": "LAL", "spread_home": 6.0, "total": 229.0}])
    res = P.price_today(events, logs, games, booster, meta, today=DAY)
    bt = meta["backtest"]
    out = {"generated_at": now.isoformat(timespec="seconds"), "games": res["games"], "unmatched": res["unmatched"],
           "note": None, "credits_used": len(events),
           "model": {"version": meta["version"], "trained_through": meta["trained_through"],
                     "backtest": {k: bt[k] for k in ("n", "mae_model", "mae_last10", "logloss_model", "logloss_last10", "logloss_coinflip")}}}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
