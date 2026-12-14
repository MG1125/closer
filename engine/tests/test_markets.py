"""Kalshi + options pricer, tested on fixtures shaped like Kalshi's documented responses and on
synthetic option chains where the right answer is known in closed form."""
import math
from datetime import date, datetime

import numpy as np
import pytest
from scipy.stats import norm

from closer import markets as M

ET = M.ET


# ---------------------------------------------------------------- helpers

def fake_get(tables):
    """tables: series -> list of market dicts. Serves /markets and /series the way Kalshi does."""
    def get(path, **q):
        if path.startswith("/series/"):
            s = path.split("/")[-1]
            return {"series": {"ticker": s, "fee_type": "quadratic", "fee_multiplier": 0.5 if "INX" in s or "NASDAQ" in s else 1}}
        return {"markets": tables.get(q.get("series_ticker"), []), "cursor": ""}
    return get


class FakeChains:
    """Option chain priced off a known smile: sigma(K) = base + slope * ln(K/F)."""
    def __init__(self, F=6000.0, base=0.16, slope=-0.8, expiry=date(2026, 12, 4), step=5.0, now=None):
        self.F, self.base, self.slope, self.exp, self.step = F, base, slope, expiry, step
        self.now = now

    def vol(self, K):
        return max(self.base + self.slope * math.log(K / self.F), 0.03)

    def spot(self, sym):
        return self.F

    def expiries(self, sym):
        return [self.exp, date(2026, 12, 11)]

    def chain(self, sym, expiry):
        T = (datetime.combine(expiry, M.CLOSE, ET) - self.now).total_seconds() / (365.25 * 86400)
        disc = math.exp(-M.RATE * T)
        rows = []
        for K in np.arange(self.F * 0.9, self.F * 1.1, self.step):
            s = self.vol(K) * math.sqrt(T)
            c = float(M.b76_call(self.F, K, s))
            p = c - (self.F - K)
            for t, px in (("call", c), ("put", p)):
                mid = px * disc
                rows.append({"type": t, "strike": float(K), "bid": max(mid - 0.05, 0.01), "ask": mid + 0.05,
                             "iv": self.vol(K), "symbol": ("SPXW" if t else "") + "X"})
        return rows


def kmarket(ev, strike_type, lo=None, hi=None, yes_bid=None, yes_ask=None, ticker=None, sub=None):
    m = {"ticker": ticker or f"{ev}-T{lo or hi}", "event_ticker": ev, "strike_type": strike_type,
         "floor_strike": lo, "cap_strike": hi, "yes_sub_title": sub}
    for k, v in (("yes_bid", yes_bid), ("yes_ask", yes_ask)):
        if v is not None:
            m[f"{k}_dollars"] = f"{v:.4f}"
    if yes_bid is not None:
        m["no_ask_dollars"] = f"{1 - yes_bid:.4f}"
    if yes_ask is not None:
        m["no_bid_dollars"] = f"{1 - yes_ask:.4f}"
    return m


# ---------------------------------------------------------------- parsing

def test_event_time_and_prices():
    d, at = M.event_time("KXINXU-26NOV10H1600")
    assert d == date(2026, 11, 10) and at.hour == 16 and at.tzinfo == ET
    assert M.event_time("KXNBAGAME-26MAY04PHINYK") == (date(2026, 5, 4), None)
    assert M.price({"yes_ask_dollars": "0.5500"}, "yes_ask") == 0.55
    assert M.price({"yes_ask": 37}, "yes_ask") == 0.37          # older integer cents
    assert M.price({"yes_ask_dollars": "0.0000"}, "yes_ask") is None


@pytest.mark.parametrize("sport,code,label,want", [
    ("NFL", "JAC", "Jacksonville", "JAX"), ("NFL", "PIT", "Pittsburgh", "PIT"), ("NFL", "LAR", None, "LA"),
    ("NFL", "XX", "Jaguars", "JAX"), ("NFL", "XX", "Los Angeles", None),       # two LA teams: ambiguous
    ("NBA", "GS", "Golden State", "GSW"), ("NBA", "XX", "76ers", "PHI"), ("NBA", "XX", "Trail Blazers", "POR"),
])
def test_team_codes(sport, code, label, want):
    assert M.team_code(sport, code, label) == want


def test_kalshi_games_maps_both_teams():
    ev = "KXNFLGAME-26DEC14PITJAC"
    get = fake_get({"KXNFLGAME": [
        kmarket(ev, "custom", ticker=ev + "-PIT", sub="Pittsburgh", yes_bid=0.25, yes_ask=0.27),
        kmarket(ev, "custom", ticker=ev + "-JAC", sub="Jacksonville", yes_bid=0.73, yes_ask=0.75),
    ]})
    (g,) = M.kalshi_games("NFL", get)
    assert g["date"] == "2026-12-14" and g["fee_mult"] == 1
    assert g["teams"]["JAX"]["ask"] == 0.75 and g["teams"]["PIT"]["bid"] == 0.25


# ---------------------------------------------------------------- option math

def test_implied_vol_round_trip():
    F, K = 6000.0, np.array([5700.0, 6000.0, 6300.0])
    s = np.array([0.05, 0.03, 0.025])
    c = M.b76_call(F, K, s)
    assert np.allclose(M.implied_s(c, F, K, np.ones(3, bool)), s, atol=1e-6)
    put = c - (F - K)
    assert np.allclose(M.implied_s(put, F, K, np.zeros(3, bool)), s, atol=1e-6)


def test_flat_smile_digital_is_n_d2():
    now = datetime(2026, 12, 2, 12, 0, tzinfo=ET)
    ch = FakeChains(slope=0.0, now=now)
    exp = datetime.combine(ch.exp, M.CLOSE, ET)
    sm = M.build_smile(ch.chain("^SPX", ch.exp), 6000.0, exp, now, "SPXW")
    T = (exp - now).total_seconds() / (365.25 * 86400)
    s = 0.16 * math.sqrt(T)
    for X in (5900.0, 6000.0, 6100.0):
        d2 = (math.log(6000.0 / X) - 0.5 * s * s) / s
        assert abs(float(sm.prob_above(X)) - norm.cdf(d2)) < 0.004


def test_skew_raises_upside_digital_above_n_d2():
    """With put skew (vol falling as strike rises) the call spread slope beats N(d2). Delta would be
    wrong in the other direction (N(d1) > N(d2)), which is why ThetaDesk's delta isn't used here."""
    now = datetime(2026, 12, 2, 12, 0, tzinfo=ET)
    ch = FakeChains(slope=-0.8, now=now)
    exp = datetime.combine(ch.exp, M.CLOSE, ET)
    sm = M.build_smile(ch.chain("^SPX", ch.exp), 6000.0, exp, now, "SPXW")
    T = (exp - now).total_seconds() / (365.25 * 86400)
    X = 6050.0
    s = ch.vol(X) * math.sqrt(T)
    flat = norm.cdf((math.log(6000.0 / X) - 0.5 * s * s) / s)
    assert float(sm.prob_above(X)) > flat + 0.01


def test_trading_minutes_counts_session_and_overnight():
    wed3 = datetime(2026, 12, 2, 15, 0, tzinfo=ET)
    assert M.trading_minutes(wed3, datetime(2026, 12, 2, 16, 0, tzinfo=ET)) == 60
    assert M.trading_minutes(wed3, datetime(2026, 12, 3, 10, 0, tzinfo=ET)) == 60 + M.OVERNIGHT_MIN + 30
    fri = datetime(2026, 12, 4, 15, 0, tzinfo=ET)
    assert M.trading_minutes(fri, datetime(2026, 12, 7, 9, 45, tzinfo=ET)) == 60 + M.OVERNIGHT_MIN + 15


# ---------------------------------------------------------------- end to end

def test_index_events_price_a_ladder_and_recenter_on_kalshi():
    now = datetime(2026, 12, 2, 12, 0, tzinfo=ET)
    ch = FakeChains(F=6000.0, slope=0.0, expiry=date(2026, 12, 2), now=now)
    ev = "KXINXU-26DEC02H1600"
    # Kalshi's ladder is centered 10 points higher than the (delayed) options
    ladder = [kmarket(ev, "greater", lo=X, yes_bid=q - 0.01, yes_ask=q + 0.01)
              for X, q in ((5990.0, 0.80), (6000.0, 0.65), (6010.0, 0.50), (6020.0, 0.35), (6030.0, 0.22))]
    rng = "KXINX-26DEC02H1600"
    buckets = [kmarket(rng, "less", hi=5974.9999, yes_bid=0.08, yes_ask=0.10)]
    buckets += [kmarket(rng, "between", lo=lo, hi=lo + 24.9999, yes_bid=q - 0.01, yes_ask=q + 0.01)
                for lo, q in ((5975.0, 0.22), (6000.0, 0.38), (6025.0, 0.22))]
    buckets += [kmarket(rng, "greater", lo=6050.0, yes_bid=0.08, yes_ask=0.10)]
    get = fake_get({"KXINXU": ladder, "KXINX": buckets})
    notes = []
    evs = M.index_events(get, ch, now, notes=notes)
    assert not notes, notes
    above = next(e for e in evs if e["series"] == "KXINXU")
    o = above["options"]
    assert abs(o["median_raw"] - 6000) < 3 and abs(o["median_kalshi"] - 6010) < 1 and o["centered"]
    p = {c["lo"]: c["p"] for c in above["contracts"]}
    assert abs(p[6010.0] - 0.5) < 0.02                     # recentered on Kalshi's median
    assert p[5990.0] > p[6010.0] > p[6030.0]
    assert above["fee_mult"] == 0.5 and above["contracts"][0]["yes_ask"] is not None
    rng_ev = next(e for e in evs if e["series"] == "KXINX")
    assert abs(sum(c["p"] for c in rng_ev["contracts"]) - 1) < 0.03   # buckets cover everything


def test_build_survives_a_dead_kalshi(tmp_path):
    def boom(path, **q):
        raise OSError("no route to host")
    out = M.build(web=tmp_path, get=boom, chains=FakeChains(now=datetime(2026, 12, 2, 12, tzinfo=ET)),
                  now=datetime(2026, 12, 2, 12, tzinfo=ET))
    assert out["games"] == [] and out["index"] == [] and out["notes"]
    assert (tmp_path / "markets.js").read_text().startswith("window.CLOSER_MARKETS = ")


def test_index_contracts_wait_for_market_hours():
    notes = []
    night = datetime(2026, 12, 10, 0, 50, tzinfo=ET)
    assert M.index_events(fake_get({}), FakeChains(now=night), night, notes=notes) == []
    assert "closed" in notes[0]
    assert M.market_open(datetime(2026, 12, 10, 10, 0, tzinfo=ET))
    assert not M.market_open(datetime(2026, 12, 12, 11, 0, tzinfo=ET))          # Saturday


def test_noisy_quotes_still_give_a_smooth_ladder():
    """Jitter every option quote; range buckets must stay smooth and never go negative."""
    import random
    random.seed(3)
    now = datetime(2026, 12, 2, 12, 0, tzinfo=ET)
    ch = FakeChains(slope=-0.8, expiry=date(2026, 12, 2), now=now)
    rows = ch.chain("^SPX", ch.exp)
    for r in rows:
        bump = 1 + random.uniform(-0.08, 0.08)
        r["bid"], r["ask"] = r["bid"] * bump, r["ask"] * bump
    sm = M.build_smile(rows, 6000.0, datetime.combine(ch.exp, M.CLOSE, ET), now, "SPXW")
    edges = np.arange(5900.0, 6101.0, 25.0)
    above = np.array([float(sm.prob_above(x)) for x in edges])
    buckets = above[:-1] - above[1:]
    assert (np.diff(above) <= 1e-9).all() and (buckets >= 0).all()
    # no zigzag: bucket sizes rise to a single peak and fall
    peak = int(np.argmax(buckets))
    assert (np.diff(buckets[:peak + 1]) >= -0.004).all() and (np.diff(buckets[peak:]) <= 0.004).all()
