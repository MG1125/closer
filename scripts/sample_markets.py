"""A made up markets payload for screenshots and layout checks (never shipped as web/markets.js).

Prices Kalshi style ladders with a longshot bias against a synthetic options chain, runs them through
the real pricer (closer.markets), and puts game winner asks next to the current slate.
Usage: python scripts/sample_markets.py > /tmp/markets.json
"""
import json
import math
import random
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from closer import markets as M  # noqa: E402

random.seed(7)
now = datetime.now(timezone.utc).astimezone(M.ET)


class Chains:
    LEVEL = {"^SPX": 6880.0, "^NDX": 25400.0}

    def spot(self, sym):
        return self.LEVEL[sym]

    def expiries(self, sym):
        d = now.date()
        return [d + timedelta(days=i) for i in range(0, 10) if (d + timedelta(days=i)).weekday() < 5]

    def chain(self, sym, expiry):
        F = self.LEVEL[sym]
        T = max((datetime.combine(expiry, M.CLOSE, M.ET) - now).total_seconds() / (365.25 * 86400), 1e-4)
        rows = []
        for K in [F * (1 + x / 400) for x in range(-40, 41)]:
            vol = max(0.15 - 0.9 * math.log(K / F), 0.06)
            c = float(M.b76_call(F, K, vol * math.sqrt(T)))
            for t, px in (("call", c), ("put", c - (F - K))):
                rows.append({"type": t, "strike": round(K, 1), "bid": max(px - 0.1, 0.05), "ask": px + 0.1,
                             "iv": vol, "symbol": M.PM_ROOT["SPX" if "SPX" in sym else "NDX"]})
        return rows


def ladder(series, ev, level, step, n, vol_pts, kind, bias=0.04):
    """Kalshi quotes: a normal around `level`, with cheap contracts priced up (the longshot bias)."""
    out = []
    phi = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    def quote(q):
        q = q + bias * (0.5 - abs(q - 0.5)) * (1 if q < 0.5 else -1) * 0.6 + (0.02 if q < 0.12 else 0)
        mid = min(max(q, 0.01), 0.99)
        return round(max(mid - 0.01, 0.01), 2), round(min(mid + 0.01, 0.99), 2)
    base = round(level / step) * step
    if kind == "above":
        for i in range(-n, n + 1):
            X = base + i * step
            b, a = quote(1 - phi((X - level) / vol_pts))
            out.append({"ticker": f"{ev}-T{X:.0f}", "event_ticker": ev, "strike_type": "greater", "floor_strike": X,
                        "yes_bid_dollars": f"{b:.4f}", "yes_ask_dollars": f"{a:.4f}",
                        "no_bid_dollars": f"{1 - a:.4f}", "no_ask_dollars": f"{1 - b:.4f}", "volume_fp": "1200"})
    else:
        edges = [base + i * step for i in range(-n, n + 1)]
        cuts = [-math.inf] + edges + [math.inf]
        for lo, hi in zip(cuts[:-1], cuts[1:]):
            q = phi((hi - level) / vol_pts) - phi((lo - level) / vol_pts)
            b, a = quote(q)
            st = "less" if lo == -math.inf else "greater" if hi == math.inf else "between"
            out.append({"ticker": f"{ev}-B{(lo if lo != -math.inf else hi):.0f}", "event_ticker": ev, "strike_type": st,
                        "floor_strike": None if lo == -math.inf else lo,
                        "cap_strike": None if hi == math.inf else hi - 0.0001,
                        "yes_bid_dollars": f"{b:.4f}", "yes_ask_dollars": f"{a:.4f}",
                        "no_bid_dollars": f"{1 - a:.4f}", "no_ask_dollars": f"{1 - b:.4f}", "volume_fp": "800"})
    return out


def main():
    d = now.date() + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    tag = d.strftime("%y%b%d").upper()
    tables = {
        "KXINXU": ladder("KXINXU", f"KXINXU-{tag}H1600", 6886.0, 10, 6, 52.0, "above"),
        "KXINX": ladder("KXINX", f"KXINX-{tag}H1600", 6886.0, 25, 3, 52.0, "range"),
        "KXNASDAQ100U": ladder("KXNASDAQ100U", f"KXNASDAQ100U-{tag}H1600", 25440.0, 50, 5, 260.0, "above"),
    }
    data = json.loads((ROOT / "web" / "data.js").read_text().split("=", 1)[1].rstrip().rstrip(";"))
    games = []
    for g in data["slate"]["games"][:14]:
        pm = g["p_market_home"]
        nudge = random.choice([-0.05, -0.02, 0, 0.01, 0.03])
        ah = round(min(max(pm + nudge + 0.015, 0.03), 0.97), 2)
        aa = round(min(max(1 - pm - nudge + 0.015, 0.03), 0.97), 2)
        games.append({"sport": g["sport"], "date": g["start"][:10], "event": f"KX{g['sport']}GAME-{g['id']}", "fee_mult": 1,
                      "teams": {g["home"]["abbr"]: {"bid": ah - 0.01, "ask": ah, "ticker": "x"},
                                g["away"]["abbr"]: {"bid": aa - 0.01, "ask": aa, "ticker": "y"}}})

    def get(path, **q):
        if path.startswith("/series/"):
            return {"series": {"fee_multiplier": 0.5}}
        return {"markets": tables.get(q.get("series_ticker"), []), "cursor": ""}

    notes = []
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "games": games,
           "index": M.index_events(get, Chains(), now, notes=notes), "notes": notes}
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    main()
