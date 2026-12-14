"""Prediction markets: Kalshi prices next to a fair value.

Two jobs, both on public data (no Kalshi account or key needed to read prices):

1. Game winner prices on Kalshi for NFL and NBA, mapped to Closer's team codes so the app can
   show them beside the sportsbook line. The model's win chance is already in the app.
2. S&P 500 and Nasdaq-100 contracts (above/below and range), priced from the index options
   market. The chance the index finishes above X is the slope of call prices across strikes
   (a very tight call spread), so the volatility skew is included. Delta is not used.

Options quotes are about 15 minutes delayed and Kalshi is live, so by default each event's
options distribution is shifted to Kalshi's own median and only its shape (width and tails) is
compared. That's where prediction markets tend to be off: the longshot bias in the tails.

Writes web/markets.js (window.CLOSER_MARKETS) in a few seconds, separate from the model feed.

NOTE: written against Kalshi's documented API and yfinance. This build environment can reach
neither, so run `python -m closer.markets --dry-run` on your Mac first and read the output.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import numpy as np
from scipy.special import ndtr

from .data import NBA_ABBR, NFL_FRANCHISE
from .live import NFL_FULL

ET = ZoneInfo("America/New_York")
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
WEB = Path(__file__).resolve().parents[2] / "web"

SPORT_SERIES = {"NFL": "KXNFLGAME", "NBA": "KXNBAGAME"}
# (series, underlying key, display name, kind, how many upcoming events to keep)
INDEX_SERIES = [
    ("KXINXU", "SPX", "S&P 500", "above", 3),
    ("KXINX", "SPX", "S&P 500", "range", 2),
    ("KXNASDAQ100U", "NDX", "Nasdaq 100", "above", 3),
    ("KXNASDAQ100", "NDX", "Nasdaq 100", "range", 2),
]
OPTION_SYMBOL = {"SPX": "^SPX", "NDX": "^NDX"}
PM_ROOT = {"SPX": "SPXW", "NDX": "NDXP"}         # PM settled roots: they settle on the close, like Kalshi
DEFAULT_FEE_MULT = {"KXNFLGAME": 1.0, "KXNBAGAME": 1.0, "KXINXU": 0.5, "KXINX": 0.5,
                    "KXNASDAQ100U": 0.5, "KXNASDAQ100": 0.5}
RATE = 0.04                                       # discounting only; a few days of it barely matters
OPEN, CLOSE = time(9, 30), time(16, 0)
OVERNIGHT_MIN = 90                                # overnight gap counted as 90 minutes of trading variance
MAX_ROWS = 12                                     # contracts kept per event, nearest the middle first


# ------------------------------------------------------------------ Kalshi client

def _ssl_context():
    """python.org builds of Python on macOS ship without root certificates; certifi (a yfinance
    dependency) fixes that. Falls back to the system default."""
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _http_get(path: str, **params) -> dict:
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(KALSHI + path + ("?" + q if q else ""),
                                 headers={"User-Agent": "closer/0.1", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as r:
        return json.loads(r.read())


Getter = Callable[..., dict]


def kalshi_markets(series: str, get: Getter = _http_get, status: str = "open", max_pages: int = 10) -> list[dict]:
    out, cursor = [], None
    for _ in range(max_pages):
        d = get("/markets", series_ticker=series, status=status, limit=1000, cursor=cursor)
        out += d.get("markets") or []
        cursor = d.get("cursor")
        if not cursor:
            break
    return out


def fee_multiplier(series: str, get: Getter = _http_get) -> float:
    """Kalshi scales its 0.07 x P x (1 - P) fee per series (index markets have been at half)."""
    try:
        m = (get(f"/series/{series}").get("series") or {}).get("fee_multiplier")
        if m is not None:
            return float(m)
    except Exception:
        pass
    return DEFAULT_FEE_MULT.get(series, 1.0)


def price(m: dict, key: str) -> float | None:
    """A quote in dollars (0 to 1), from the current *_dollars strings or the older cent integers."""
    v = m.get(f"{key}_dollars")
    if v is None and m.get(key) is not None:
        v = float(m[key]) / 100.0
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 0.0 < v < 1.0 else None


def _count(m: dict, key: str) -> float:
    for k in (f"{key}_fp", key):
        try:
            return float(m[k])
        except (KeyError, TypeError, ValueError):
            continue
    return 0.0


_EVENT_TIME = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})(?:H(\d{2})(\d{2}))?")
_MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def event_time(event_ticker: str) -> tuple[date | None, datetime | None]:
    """KXINXU-26NOV10H1600 -> (2026-11-10, 4pm ET). KXNBAGAME-26MAY04PHINYK -> (2026-05-04, None)."""
    m = _EVENT_TIME.search(event_ticker or "")
    if not m or m.group(2) not in _MONTHS:
        return None, None
    d = date(2000 + int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3)))
    at = datetime.combine(d, time(int(m.group(4)), int(m.group(5))), ET) if m.group(4) else None
    return d, at


# ------------------------------------------------------------------ sports

FULL = {"NFL": NFL_FULL, "NBA": NBA_ABBR}
TEAM_ALIAS = {
    "NFL": {"JAC": "JAX", "LAR": "LA", "WSH": "WAS", "GNB": "GB", "KAN": "KC", "NWE": "NE", "NOR": "NO",
            "SFO": "SF", "TAM": "TB", "LVR": "LV", "ARZ": "ARI", "HST": "HOU", "BLT": "BAL", "CLV": "CLE"}
           | NFL_FRANCHISE,
    "NBA": {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "BRK": "BKN",
            "PHO": "PHX", "CHO": "CHA", "NJ": "BKN"},
}


def team_code(sport: str, code: str | None, label: str | None) -> str | None:
    """Kalshi's team code and label -> Closer's abbreviation, or None when it's ambiguous."""
    abbrs = set(FULL[sport].values())
    c = (code or "").upper()
    if c in abbrs:
        return c
    if c in TEAM_ALIAS[sport]:
        return TEAM_ALIAS[sport][c]
    lab = re.sub(r"\s+", " ", (label or "").strip().lower())
    if not lab:
        return None
    last = lab.split(" ")[-1]
    hits = {a for full, a in FULL[sport].items()
            if re.search(rf"\b{re.escape(lab)}\b", full.lower())
            or (len(last) > 3 and full.lower().split(" ")[-1] == last)}
    return hits.pop() if len(hits) == 1 else None


def kalshi_games(sport: str, get: Getter = _http_get) -> list[dict]:
    """One entry per game: both teams' Kalshi yes bid/ask, keyed by Closer's team codes."""
    series = SPORT_SERIES[sport]
    mult = fee_multiplier(series, get)
    by_event: dict[str, list[dict]] = defaultdict(list)
    for m in kalshi_markets(series, get):
        by_event[m.get("event_ticker", "")].append(m)
    games = []
    for ev, ms in by_event.items():
        d, _ = event_time(ev)
        teams = {}
        for m in ms:
            t = team_code(sport, (m.get("ticker") or "").rsplit("-", 1)[-1], m.get("yes_sub_title"))
            if t:
                teams[t] = {"bid": price(m, "yes_bid"), "ask": price(m, "yes_ask"), "ticker": m.get("ticker"),
                            "volume": _count(m, "volume")}
        if d and len(teams) == 2:
            games.append({"sport": sport, "date": d.isoformat(), "event": ev, "fee_mult": mult, "teams": teams})
    return games


# ------------------------------------------------------------------ option math (Black 76 on the forward)

def b76_call(F, K, s):
    """Undiscounted call on the forward. s is total volatility, sigma * sqrt(T)."""
    F, K, s = np.asarray(F, float), np.asarray(K, float), np.maximum(np.asarray(s, float), 1e-9)
    d1 = (np.log(F / K) + 0.5 * s * s) / s
    return F * ndtr(d1) - K * ndtr(d1 - s)


def implied_s(px, F, K, is_call, iters: int = 80):
    """Total volatility from an undiscounted price, by bisection (vectorized). NaN when no solution."""
    px, K, is_call = np.asarray(px, float), np.asarray(K, float), np.asarray(is_call, bool)
    intrinsic = np.where(is_call, np.maximum(F - K, 0), np.maximum(K - F, 0))
    lo, hi = np.full_like(px, 1e-5), np.full_like(px, 1.5)
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        c = b76_call(F, K, mid)
        model = np.where(is_call, c, c - (F - K))
        above = model > px
        hi, lo = np.where(above, mid, hi), np.where(above, lo, mid)
    s = 0.5 * (lo + hi)
    ok = (px > intrinsic + 1e-9) & (s < 1.49)
    return np.where(ok, s, np.nan)


def trading_minutes(a: datetime, b: datetime) -> float:
    """Regular session minutes between a and b, plus a fixed slice of variance for each open in (a, b]."""
    if b <= a:
        return 0.0
    a, b = a.astimezone(ET), b.astimezone(ET)
    total, d = 0.0, a.date()
    while d <= b.date():
        if d.weekday() < 5:
            o, c = datetime.combine(d, OPEN, ET), datetime.combine(d, CLOSE, ET)
            s, e = max(a, o), min(b, c)
            if e > s:
                total += (e - s).total_seconds() / 60.0
            if a < o <= b:
                total += OVERNIGHT_MIN
        d += timedelta(days=1)
    return total


@dataclass
class Smile:
    """Total volatility s(k), k = ln(K / F), for one expiry, read off the options chain."""
    expiry: datetime
    F: float
    k: np.ndarray
    s: np.ndarray
    source: str = "quotes"
    _coef: np.ndarray | None = field(default=None, repr=False)

    def __post_init__(self):
        # A smooth quadratic in moneyness, weighted toward the money, instead of a curve through every
        # quote: the chance comes from the curve's slope, and noisy quotes make a wiggly slope.
        atm = float(self.s[np.argmin(np.abs(self.k))])
        z = self.k / max(atm, 1e-4)                      # moneyness in standard deviations
        near = np.abs(z) <= 4.0                          # far wings are mostly bid/ask noise
        if near.sum() < 5:
            near = np.ones_like(z, bool)
        k, sv, w = self.k[near], self.s[near], np.exp(-0.25 * z[near] ** 2)
        self._coef = np.polyfit(k, sv, 2 if len(k) >= 6 else 1, w=w)

    def s_at(self, k):
        k = np.clip(np.asarray(k, float), self.k[0], self.k[-1])     # flat wings beyond the quotes
        return np.maximum(np.polyval(self._coef, k), 1e-4)

    def prob_above(self, X, rho: float = 1.0, F: float | None = None):
        """P(index > X) at a time with rho of this expiry's variance left, from the call price slope.
        Scaling keeps standardized moneyness fixed: s_t(k) = sqrt(rho) * s(k / sqrt(rho))."""
        F = self.F if F is None else F
        X = np.asarray(X, float)
        h = max(F * 5e-4, 0.5)
        r = math.sqrt(max(rho, 1e-6))

        def call(K):
            return b76_call(F, K, r * self.s_at(np.log(K / F) / r))
        return np.clip((call(X - h) - call(X + h)) / (2 * h), 0.0, 1.0)

    def median(self, rho: float = 1.0, F: float | None = None) -> float:
        F = self.F if F is None else F
        lo, hi = F * 0.8, F * 1.2
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if self.prob_above(mid, rho, F) > 0.5:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)


def build_smile(chain, F_hint: float, expiry: datetime, now: datetime, root: str | None = None) -> Smile | None:
    """chain: rows with type ('call'/'put'), strike, bid, ask, iv, symbol. Uses out of the money mids;
    falls back to the quoted IV column when the market is closed and bids are zero."""
    T = max((expiry - now).total_seconds() / (365.25 * 86400), 1e-6)
    grow = math.exp(RATE * T)
    rows = [r for r in chain if r.get("strike")]
    if root and any(str(r.get("symbol", "")).startswith(root) for r in rows):
        rows = [r for r in rows if str(r.get("symbol", "")).startswith(root)]
    mid = {}
    for r in rows:
        b, a = r.get("bid") or 0, r.get("ask") or 0
        if b > 0 and a >= b:
            mid[(r["type"], float(r["strike"]))] = 0.5 * (a + b) * grow
    # forward from put call parity at the strikes nearest the hint
    both = sorted({K for (t, K) in mid if ("call", K) in mid and ("put", K) in mid}, key=lambda K: abs(K - F_hint))[:5]
    F = float(np.median([K + mid[("call", K)] - mid[("put", K)] for K in both])) if len(both) >= 3 else F_hint
    ks, ss = [], []
    for (t, K), px in mid.items():
        if (t == "call") == (K >= F) and abs(K / F - 1) < 0.12:
            s = implied_s(np.array([px]), F, np.array([K]), np.array([t == "call"]))[0]
            if np.isfinite(s):
                ks.append(math.log(K / F)); ss.append(s)
    source = "quotes"
    if len(ks) < 6:                                   # closed market: use the chain's own IV column
        ks, ss, source = [], [], "iv"
        for r in rows:
            K, iv = float(r["strike"]), r.get("iv") or 0
            if (r["type"] == "call") == (K >= F) and abs(K / F - 1) < 0.12 and 0.02 < iv < 3:
                ks.append(math.log(K / F)); ss.append(iv * math.sqrt(T))
    if len(ks) < 5:
        return None
    o = np.argsort(ks)
    k, s = np.array(ks)[o], np.array(ss)[o]
    k, idx = np.unique(k, return_index=True)
    s = s[idx]
    med = np.array([np.median(s[max(0, i - 2): i + 3]) for i in range(len(s))])   # drop stray quotes
    keep = np.abs(s - med) <= 0.25 * med
    if keep.sum() < 5:
        return None
    return Smile(expiry=expiry, F=F, k=k[keep], s=s[keep], source=source)


# ------------------------------------------------------------------ options data (yfinance)

class YahooChains:
    """Index option chains from Yahoo Finance via yfinance (same source ThetaDesk uses)."""

    def __init__(self):
        import yfinance as yf                          # only needed for this job
        self._yf, self._tk = yf, {}

    def _ticker(self, sym):
        if sym not in self._tk:
            self._tk[sym] = self._yf.Ticker(sym)
        return self._tk[sym]

    def spot(self, sym: str) -> float:
        tk = self._ticker(sym)
        for read in (lambda: tk.fast_info.last_price, lambda: tk.fast_info["lastPrice"]):
            try:
                v = float(read())
                if v > 0:
                    return v
            except Exception:
                continue
        return float(tk.history(period="5d")["Close"].iloc[-1])

    def expiries(self, sym: str) -> list[date]:
        return sorted(date.fromisoformat(e) for e in (self._ticker(sym).options or ()))

    def chain(self, sym: str, expiry: date) -> list[dict]:
        ch = self._ticker(sym).option_chain(expiry.isoformat())
        rows = []
        for df, t in ((ch.calls, "call"), (ch.puts, "put")):
            for r in df.itertuples(index=False):
                rows.append({"type": t, "strike": float(r.strike), "bid": _num(r.bid), "ask": _num(r.ask),
                             "iv": _num(r.impliedVolatility), "symbol": str(r.contractSymbol)})
        return rows


def _num(x) -> float:
    try:
        x = float(x)
        return 0.0 if math.isnan(x) else x
    except (TypeError, ValueError):
        return 0.0


# ------------------------------------------------------------------ index contracts

def _label(st: str, lo, hi) -> str:
    if st in ("greater", "greater_or_equal") and lo is not None:
        return f"{lo:,.0f} or above"
    if st in ("less", "less_or_equal") and hi is not None:
        return f"Below {round(hi):,}"
    if st == "between" and lo is not None and hi is not None:
        return f"{lo:,.0f} to {round(hi):,}"
    return "?"


def contract_prob(m: dict, above: Callable[[float], float]) -> float | None:
    st, lo, hi = m.get("strike_type"), m.get("floor_strike"), m.get("cap_strike")
    if st in ("greater", "greater_or_equal") and lo is not None:
        return float(above(lo))
    if st in ("less", "less_or_equal") and hi is not None:
        return float(1 - above(hi))
    if st == "between" and lo is not None and hi is not None:
        return float(max(above(lo) - above(hi), 0.0))
    return None


def kalshi_median(ms: list[dict], kind: str) -> float | None:
    """Where Kalshi's own prices put the 50/50 level, from two sided mids."""
    pts = []
    if kind == "above":
        for m in ms:
            b, a = price(m, "yes_bid"), price(m, "yes_ask")
            if b and a and m.get("floor_strike") is not None:
                pts.append((float(m["floor_strike"]), 0.5 * (a + b)))
        if len(pts) < 3:
            return None
        pts.sort()
        X = np.array([p[0] for p in pts]); q = np.minimum.accumulate(np.array([p[1] for p in pts]))
    else:
        buckets = []
        for m in ms:
            b, a = price(m, "yes_bid"), price(m, "yes_ask")
            mid = 0.5 * (a + b) if (a and b) else (a or 0) / 2
            edge = m.get("floor_strike") if m.get("strike_type") != "less" else -np.inf
            buckets.append((edge if edge is not None else -np.inf, mid))
        tot = sum(b[1] for b in buckets)
        if len(buckets) < 4 or tot <= 0:
            return None
        buckets.sort()
        X = np.array([b[0] for b in buckets[1:]], float)
        q = np.array([sum(x[1] for x in buckets[i:]) / tot for i in range(1, len(buckets))])
    if not (q[0] >= 0.5 >= q[-1]):
        return None
    i = int(np.argmax(q < 0.5))
    x0, x1, q0, q1 = X[i - 1], X[i], q[i - 1], q[i]
    return float(x0 + (q0 - 0.5) / max(q0 - q1, 1e-9) * (x1 - x0))


def market_open(now: datetime) -> bool:
    now = now.astimezone(ET)
    return now.weekday() < 5 and OPEN <= now.time() <= CLOSE


def index_events(get: Getter = _http_get, chains=None, now: datetime | None = None,
                 recenter: bool = True, notes: list | None = None) -> list[dict]:
    now = (now or datetime.now(timezone.utc)).astimezone(ET)
    notes = notes if notes is not None else []
    if not market_open(now):
        # Outside 9:30 to 4 ET the free option quotes are last night's close: too stale to price from.
        notes.append("Stock market closed: S&P and Nasdaq contracts are priced 9:30 am to 4 pm ET on weekdays")
        return []
    chains = chains or YahooChains()
    smiles: dict[tuple[str, date], Smile | None] = {}
    spot: dict[str, float] = {}
    expiries: dict[str, list[date]] = {}
    out = []
    for series, und, name, kind, keep in INDEX_SERIES:
        try:
            ms = kalshi_markets(series, get)
        except Exception as e:
            notes.append(f"{series}: Kalshi unavailable ({e})")
            continue
        mult = fee_multiplier(series, get)
        by_event: dict[str, list[dict]] = defaultdict(list)
        for m in ms:
            by_event[m.get("event_ticker", "")].append(m)
        timed = []
        for ev, group in by_event.items():
            _, at = event_time(ev)
            if at is None:
                ct = group[0].get("close_time")
                at = datetime.fromisoformat(ct.replace("Z", "+00:00")).astimezone(ET) if ct else None
            if at and trading_minutes(now, at) >= 5 and at - now < timedelta(days=8):
                timed.append((at, ev, group))
        for at, ev, group in sorted(timed)[:keep]:
            try:
                sym = OPTION_SYMBOL[und]
                if und not in spot:
                    spot[und], expiries[und] = chains.spot(sym), chains.expiries(sym)
                exp_d = next((e for e in expiries[und] if e >= at.date()), None)
                if exp_d is None:
                    notes.append(f"{ev}: no option expiry on or after {at.date()}")
                    continue
                if (und, exp_d) not in smiles:
                    smiles[(und, exp_d)] = build_smile(chains.chain(sym, exp_d), spot[und],
                                                       datetime.combine(exp_d, CLOSE, ET), now, PM_ROOT[und])
                sm = smiles[(und, exp_d)]
                if sm is None:
                    notes.append(f"{ev}: not enough option quotes to price")
                    continue
                if sm.source == "iv":                 # no live option quotes (market closed): don't guess
                    notes.append(f"{ev}: options market closed, priced after 9:30 am ET")
                    continue
                rho = trading_minutes(now, at) / max(trading_minutes(now, sm.expiry), 1e-9)
                med_o = sm.median(rho)
                med_k = kalshi_median(group, kind) if recenter else None
                F = sm.F * (med_k / med_o) if med_k else sm.F
                rows = []
                for m in group:
                    p = contract_prob(m, lambda X: sm.prob_above(X, rho, F))
                    if p is None:
                        continue
                    lo, hi = m.get("floor_strike"), m.get("cap_strike")
                    rows.append({
                        "ticker": m.get("ticker"), "label": _label(m.get("strike_type"), lo, hi),
                        "type": m.get("strike_type"), "lo": lo, "hi": hi, "p": round(p, 4),
                        "yes_bid": price(m, "yes_bid"), "yes_ask": price(m, "yes_ask"),
                        "no_bid": price(m, "no_bid"), "no_ask": price(m, "no_ask"),
                        "volume": _count(m, "volume"), "oi": _count(m, "open_interest"),
                    })
                rows = [r for r in rows if 0.02 <= r["p"] <= 0.98 or 0.02 <= (r["yes_ask"] or 0) <= 0.98]
                rows = sorted(rows, key=lambda r: abs(r["p"] - 0.5))[:MAX_ROWS]
                rows.sort(key=lambda r: (r["lo"] if r["lo"] is not None else -1e18))
                if not rows:
                    continue
                out.append({
                    "series": series, "event": ev, "underlying": name, "kind": kind,
                    "settle": at.isoformat(), "fee_mult": mult,
                    "options": {"expiry": exp_d.isoformat(), "source": sm.source, "spot": round(spot[und], 2),
                                "forward": round(sm.F, 2), "median_options": round(med_o * F / sm.F if med_k else med_o, 2),
                                "median_raw": round(med_o, 2), "median_kalshi": round(med_k, 2) if med_k else None,
                                "centered": bool(med_k), "vol": round(float(sm.s_at(0.0)) / math.sqrt(
                                    max((sm.expiry - now).total_seconds() / (365.25 * 86400), 1e-6)), 4)},
                    "contracts": rows,
                })
            except Exception as e:
                notes.append(f"{ev}: {type(e).__name__}: {e}")
    return out


# ------------------------------------------------------------------ build and write

def build(web: Path = WEB, get: Getter = _http_get, chains=None, now: datetime | None = None,
          sports=("NFL", "NBA"), index: bool = True, write: bool = True) -> dict:
    notes: list[str] = []
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "games": [], "index": [],
           "notes": notes}
    for sport in sports:
        try:
            out["games"] += kalshi_games(sport, get)
        except Exception as e:
            notes.append(f"{sport} games: Kalshi unavailable ({e})")
    if index:
        try:
            out["index"] = index_events(get, chains, now, notes=notes)
        except Exception as e:                       # e.g. yfinance missing or Yahoo throttling
            notes.append(f"index contracts: {type(e).__name__}: {e}")
    if write and web.is_dir():
        (web / "markets.js").write_text("window.CLOSER_MARKETS = " + json.dumps(out, separators=(",", ":")) + ";\n")
    return out


def debug():
    """Raw samples, to check field names against what Kalshi and Yahoo actually return."""
    for series in list(SPORT_SERIES.values()) + [s[0] for s in INDEX_SERIES]:
        try:
            ms = kalshi_markets(series)
            print(f"[debug] {series}: {len(ms)} open markets, fee multiplier {fee_multiplier(series)}")
            if ms:
                keep = {k: v for k, v in ms[0].items() if k in (
                    "ticker", "event_ticker", "title", "yes_sub_title", "strike_type", "floor_strike", "cap_strike",
                    "yes_bid", "yes_ask", "yes_bid_dollars", "yes_ask_dollars", "no_ask_dollars", "close_time",
                    "status", "volume_fp", "volume")}
                print("[debug]   ", json.dumps(keep)[:600])
                print("[debug]    keys:", ",".join(sorted(ms[0].keys()))[:600])
        except Exception as e:
            print(f"[debug] {series}: {type(e).__name__}: {e}")
    try:
        ch = YahooChains()
        for und, sym in OPTION_SYMBOL.items():
            exps = ch.expiries(sym)
            print(f"[debug] {sym}: spot {ch.spot(sym):,.2f}, {len(exps)} expiries, first {exps[:4]}")
            if exps:
                rows = ch.chain(sym, exps[0])
                live = sum(1 for r in rows if r["bid"] > 0)
                roots = sorted({r["symbol"][:4] for r in rows})
                print(f"[debug]    {exps[0]}: {len(rows)} contracts, {live} with bids, roots {roots}")
    except Exception as e:
        print(f"[debug] options: {type(e).__name__}: {e}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="closer.markets", description="Kalshi prices and options fair values")
    ap.add_argument("--dry-run", action="store_true", help="print what was found, don't write web/markets.js")
    ap.add_argument("--no-index", action="store_true", help="skip the S&P and Nasdaq contracts")
    ap.add_argument("--debug", action="store_true", help="print a raw sample from each Kalshi series and option chain")
    a = ap.parse_args(argv)
    if a.debug:
        debug()
    out = build(index=not a.no_index, write=not a.dry_run)
    print(f"Kalshi games: {len(out['games'])}")
    for g in out["games"][:6]:
        print("  ", g["sport"], g["date"], {t: v["ask"] for t, v in g["teams"].items()})
    print(f"Index events: {len(out['index'])}")
    for e in out["index"]:
        o = e["options"]
        print(f"   {e['event']}: {len(e['contracts'])} contracts, options median {o['median_raw']:,.1f}"
              f" vs Kalshi {o['median_kalshi'] or float('nan'):,.1f} ({o['source']})")
    for n in out["notes"]:
        print("note:", n)
    if not a.dry_run:
        print("wrote", WEB / "markets.js")


if __name__ == "__main__":
    main()
