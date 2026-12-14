/* Closer: pure odds math, recommendations and ledger stats. No DOM, no storage.
   Same formulas as engine/closer/odds.py so the app and the engine agree.
   Money is in integer cents, like Home Budget. Loads as a plain script (window.Odds)
   so index.html also works opened straight from Finder, and as a CommonJS module for tests. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.Odds = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const isPrice = (am) => Number.isInteger(am) && Math.abs(am) >= 100 && Math.abs(am) <= 100000;
  const decimal = (am) => (am > 0 ? 1 + am / 100 : 1 + 100 / Math.abs(am));
  const implied = (am) => 1 / decimal(am);

  /** Fair American price for probability p (rounded to a whole number). */
  function american(p) {
    const q = Math.min(Math.max(p, 0.001), 0.999);
    const d = 1 / q;
    return d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1));
  }

  /** Expected profit per 1 unit staked. */
  const ev = (p, am) => p * decimal(am) - 1;

  /** Full-Kelly fraction of bankroll. */
  function kelly(p, am) {
    const b = decimal(am) - 1;
    return Math.max(0, (p * (b + 1) - 1) / b);
  }

  const overround = (home, away) => implied(home) + implied(away) - 1;

  /** Shin (1993) de-vig of a two-way market: the home side's fair probability. */
  function shinHome(home, away) {
    const q = [implied(home), implied(away)];
    const total = q[0] + q[1];
    const probs = (z) => q.map((x) => (Math.sqrt(z * z + (4 * (1 - z) * x * x) / total) - z) / (2 * (1 - z)));
    let lo = 0, hi = 0.4;
    for (let i = 0; i < 60; i++) {
      const z = (lo + hi) / 2;
      const s = probs(z).reduce((a, b) => a + b, 0);
      if (s > 1) lo = z; else hi = z;
    }
    const p = probs((lo + hi) / 2);
    return p[0] / (p[0] + p[1]);
  }

  /** Price CLV: how much better the price taken was than the close. 0.05 = beat it by 5%. */
  const clv = (taken, closing) => decimal(taken) / decimal(closing) - 1;

  const PRICE_BAND = 500;
  const inBand = (am) => Math.abs(am) <= PRICE_BAND;

  /** Stake as a fraction of bankroll: fractional Kelly with a cap, zero below the EV bar. */
  function stakeFraction(p, am, prefs) {
    if (!isPrice(am) || ev(p, am) <= prefs.minEV || !inBand(am)) return 0;
    return Math.min(prefs.kellyMult * kelly(p, am), prefs.maxFrac);
  }

  // ---------------------------------------------------------------- Kalshi

  /** Kalshi's trading fee per contract in dollars: 0.07 x P x (1 - P), scaled per series and rounded
      up to the cent per order. Biggest at 50 cents (1.75 cents), tiny near 1 and 99. */
  const kalshiFee = (px, mult = 1) => 0.07 * mult * px * (1 - px);
  // Safety checks: an "edge" this big, a Kalshi price this far from the model, or a book this thin
  // almost always means stale data or news the model hasn't seen, not free money.
  const MOVE_GAP = 0.05;      // Kalshi midpoint more than 5 points from the model's chance
  const MAX_EDGE = 0.25;      // anything over 25% is a data problem until proven otherwise
  const MAX_SPREAD = 0.04;    // Kalshi bid/ask more than 4 cents apart is too thin to trust
  function flag(c, why) {
    if (!c) return c;
    c.flag = c.flag || why; c.clears = false; c.frac = 0; c.stakeCents = 0;
    return c;
  }
  const SPORT_BAND = [1 / 6, 5 / 6];        // the same +-500 price band the sportsbook picks use
  const INDEX_BAND = [0.05, 0.95];

  /** Buying one contract at `ask` dollars when the true chance is p. Returns the cost after the fee,
      that cost as an American price (so it lines up with a sportsbook), the edge per dollar risked,
      and the stake under the user's Kelly settings. */
  function contract(p, ask, mult, prefs, band = INDEX_BAND) {
    if (!(ask > 0 && ask < 1) || !(p > 0 && p < 1)) return null;
    const cost = ask + kalshiFee(ask, mult);
    const edge = p / cost - 1;
    const ok = cost >= band[0] && cost <= band[1];
    const full = cost < 1 ? Math.max(0, (p - cost) / (1 - cost)) : 0;
    const frac = ok && edge > prefs.minEV ? Math.min(prefs.kellyMult * full, prefs.maxFrac) : 0;
    return { p, ask, cost, fee: cost - ask, am: american(cost), edge, clears: frac > 0, frac,
      stakeCents: Math.round(frac * prefs.bankrollCents) };
  }

  /** Kalshi's game winner contracts for this game, if markets.js has them (matched by teams and date). */
  function kalshiGame(game, markets) {
    if (!markets || !Array.isArray(markets.games)) return null;
    const day = Date.parse(game.start.slice(0, 10));
    let best = null;
    for (const k of markets.games) {
      if (k.sport !== game.sport || !k.teams || !k.teams[game.home.abbr] || !k.teams[game.away.abbr]) continue;
      const diff = Math.abs(Date.parse(k.date) - day) / 864e5;
      if (diff <= 1 && (!best || diff < best.diff)) best = { diff, k };
    }
    if (!best) return null;
    const k = best.k;
    return { home: k.teams[game.home.abbr], away: k.teams[game.away.abbr], mult: k.fee_mult == null ? 1 : k.fee_mult, event: k.event };
  }

  /** One side of a game on Kalshi: the model's chance against Kalshi's ask, after the fee. */
  function kalshiSide(game, side, k, prefs) {
    const q = k && k[side];
    if (!q || !q.ask) return null;
    const p = side === "home" ? game.p_model_home : 1 - game.p_model_home;
    const c = contract(p, q.ask, k.mult, prefs, SPORT_BAND);
    if (!c) return null;
    c.gap = (q.bid > 0 ? (q.bid + q.ask) / 2 : q.ask) - p;
    if (Math.abs(c.gap) > MOVE_GAP) flag(c, "moved");
    if (c.edge > MAX_EDGE) flag(c, "check");
    return c;
  }

  /** Highest Kalshi ask (dollars) that still clears `minEV` after the fee, for a true chance p. */
  function maxAsk(p, mult = 1, minEV = 0) {
    const f = 0.07 * mult, c = p / (1 + minEV);
    return f > 0 ? ((1 + f) - Math.sqrt((1 + f) * (1 + f) - 4 * f * c)) / (2 * f) : c;
  }

  /** Both sides of an index contract: the better one to buy, if either. */
  function contractLine(c, mult, prefs) {
    const yes = contract(c.p, c.yes_ask, mult, prefs);
    const no = contract(1 - c.p, c.no_ask, mult, prefs);
    const spread = c.yes_ask != null && c.yes_bid != null ? c.yes_ask - c.yes_bid : Infinity;
    if (!(c.yes_bid > 0 && c.no_bid > 0) || spread > MAX_SPREAD + 1e-9) { flag(yes, "thin"); flag(no, "thin"); }
    for (const x of [yes, no]) if (x && x.edge > MAX_EDGE) flag(x, "check");
    const best = !yes ? no : !no ? yes : (yes.edge >= no.edge ? yes : no);
    return { yes, no, best, side: best === yes ? "yes" : best === no ? "no" : null, flag: best && best.flag };
  }

  /** The app's pick for one game under the user's own thresholds (same rule as the backtest).
      With markets.js loaded, Kalshi counts as one more place to get a price. */
  function evaluate(game, prefs, markets) {
    const base = evaluateBook(game, prefs);
    const k = prefs.kalshi === false ? null : kalshiGame(game, markets);
    if (!k) return base;
    let best = base.side ? base : null;
    for (const side of ["home", "away"]) {
      const c = kalshiSide(game, side, k, prefs);
      if (c && c.clears && (!best || c.edge > best.ev)) {
        best = { side, price: c.am, p: c.p, ev: c.edge, frac: c.frac, stakeCents: c.stakeCents, venue: "kalshi", ask: c.ask };
      }
    }
    return best || base;
  }

  function evaluateBook(game, prefs) {
    const pH = game.p_model_home;
    const evH = ev(pH, game.ml_home);
    const evA = ev(1 - pH, game.ml_away);
    const h = inBand(game.ml_home) ? evH : -Infinity;
    const a = inBand(game.ml_away) ? evA : -Infinity;
    let side = null;
    if (h >= a && h > prefs.minEV) side = "home";
    else if (a > prefs.minEV) side = "away";
    if (!side) return { side: null, price: null, p: null, ev: Math.max(evH, evA), frac: 0, stakeCents: 0 };
    const price = side === "home" ? game.ml_home : game.ml_away;
    const p = side === "home" ? pH : 1 - pH;
    const frac = stakeFraction(p, price, prefs);
    return { side, price, p, ev: side === "home" ? evH : evA, frac, stakeCents: Math.round(frac * prefs.bankrollCents), venue: "book" };
  }

  /** One team's line, the way you'd do it by hand: win chance -> fair odds -> compare to the book. */
  function sideLine(game, side, prefs) {
    const p = side === "home" ? game.p_model_home : 1 - game.p_model_home;
    const book = side === "home" ? game.ml_home : game.ml_away;
    const edge = ev(p, book);
    return { side, p, fair: american(p), book, edge, clears: edge > prefs.minEV && inBand(book) };
  }

  /** Spread market versus moneyline: positive means the spread prices home higher. */
  function marketGap(game) {
    if (typeof game.p_spread_home !== "number") return null;
    return game.p_spread_home - game.p_market_home;
  }

  /** Price check for any book's number on one side. */
  function priceCheck(game, side, am, prefs) {
    const p = side === "home" ? game.p_model_home : 1 - game.p_model_home;
    if (!isPrice(am)) return { valid: false, p };
    const e = ev(p, am);
    const frac = stakeFraction(p, am, prefs);
    return {
      valid: true, p, ev: e, frac,
      stakeCents: Math.round(frac * prefs.bankrollCents),
      verdict: frac > 0 ? "bet" : (e > 0 ? "thin" : "pass"),
      breakEven: american(p),
      minPrice: american(p / (1 + prefs.minEV)),
    };
  }

  // ---------------------------------------------------------------- player props

  // No free history of prop prices exists to fit how much to trust the model over the books, so the
  // chance used is half model, half market (in log odds). Props also get a lower stake cap: limits
  // are small and a missed injury or minutes change moves the true chance a lot.
  const PROP_MODEL_WEIGHT = 0.5;
  const PROP_GAP = 0.15;          // model and market this far apart is almost always news the model lacks
  const PROP_MAX_FRAC = 0.01;     // at most 1% of bankroll on one prop
  const logit = (p) => Math.log(p / (1 - p));
  const sigmoid = (x) => 1 / (1 + Math.exp(-x));
  const clamp = (p) => Math.min(Math.max(p, 0.001), 0.999);

  /** Over chance to bet on: model and no-vig market blended in log odds. Pushes stay out of the blend. */
  function propChance(pOverModel, push, pOverMkt) {
    const live = 1 - (push || 0);
    const m = clamp(pOverModel / live);
    if (typeof pOverMkt !== "number") return m * live;
    return sigmoid(PROP_MODEL_WEIGHT * logit(m) + (1 - PROP_MODEL_WEIGHT) * logit(clamp(pOverMkt))) * live;
  }

  /** One side of a prop at a price: EV per unit (a push refunds), Kelly with pushes, capped stake. */
  function propSide(pWin, push, am, prefs) {
    if (!isPrice(am)) return null;
    const d = decimal(am), b = d - 1;
    const pLose = Math.max(0, 1 - pWin - (push || 0));
    const edge = pWin * d + (push || 0) - 1;
    const full = Math.max(0, (pWin * b - pLose) / b);
    const clears = edge > prefs.minEV && inBand(am);
    const frac = clears ? Math.min(prefs.kellyMult * full, prefs.maxFrac, PROP_MAX_FRAC) : 0;
    return { am, pWin, edge, clears, frac, stakeCents: Math.round(frac * prefs.bankrollCents), fair: american(pWin / Math.max(1e-6, 1 - (push || 0))) };
  }

  /** Both sides of one line (one point, best price per side across books) and the better of the two. */
  function propLine(line, prefs) {
    const push = line.push || 0;
    const pOver = propChance(line.p_over_model, push, line.p_over_mkt);
    const pUnder = Math.max(0, 1 - pOver - push);
    const over = line.over ? propSide(pOver, push, line.over.price, prefs) : null;
    const under = line.under ? propSide(pUnder, push, line.under.price, prefs) : null;
    if (over) over.book = line.over.book;
    if (under) under.book = line.under.book;
    let flag = null;
    if (typeof line.p_over_mkt === "number" && Math.abs(line.p_over_model / Math.max(1e-6, 1 - push) - line.p_over_mkt) > PROP_GAP) flag = "moved";
    else if (!line.books || line.books < 2) flag = "thin";
    let side = null;
    if (over && under) side = over.edge >= under.edge ? "over" : "under";
    else side = over ? "over" : under ? "under" : null;
    const best = side ? (side === "over" ? over : under) : null;
    if (best && flag) { best.clears = false; best.frac = 0; best.stakeCents = 0; }
    return { point: line.point, pOver, pUnder, push, over, under, side, best, flag };
  }

  /** A player's best line across every point the books offer. */
  function propBest(player, prefs) {
    const all = player.lines.map((l) => propLine(l, prefs));
    const main = all.find((x) => x.point === player.main) || all[0];
    const clearing = all.filter((x) => x.best && x.best.clears).sort((a, b) => b.best.edge - a.best.edge);
    return { main, pick: clearing[0] || null, all };
  }

  // ---------------------------------------------------------------- ledger

  /** Profit in cents for a settled bet (open and push are 0). */
  function betProfitCents(bet) {
    if (bet.result === "won") return Math.round(bet.stakeCents * (decimal(bet.price) - 1));
    if (bet.result === "lost") return -bet.stakeCents;
    return 0;
  }

  function ledgerStats(bets) {
    const settled = bets.filter((b) => b.result !== "open");
    const count = (r) => settled.filter((b) => b.result === r).length;
    const stakedCents = settled.filter((b) => b.result !== "push").reduce((s, b) => s + b.stakeCents, 0);
    const profitCents = settled.reduce((s, b) => s + betProfitCents(b), 0);
    const clvs = bets.filter((b) => isPrice(b.closing)).map((b) => clv(b.price, b.closing));
    return {
      won: count("won"), lost: count("lost"), push: count("push"),
      open: bets.length - settled.length,
      stakedCents, profitCents,
      roi: stakedCents > 0 ? profitCents / stakedCents : null,
      avgClv: clvs.length ? clvs.reduce((a, b) => a + b, 0) / clvs.length : null,
      beatClose: clvs.length ? clvs.filter((x) => x > 0).length / clvs.length : null,
      clvCount: clvs.length,
    };
  }

  // ------------------------------------------------------------ formatting

  const MINUS = "−";
  const sign = (s) => s.replace("-", MINUS);
  const fmt = {
    odds: (am) => (am > 0 ? "+" + am : sign(String(am))),
    pct: (x, d = 0) => (x * 100).toFixed(d) + "%",
    cents: (x) => (x == null ? "—" : Math.round(x * 100) + "¢"),
    signedPct: (x, d = 1) => sign((x >= 0 ? "+" : "") + (x * 100).toFixed(d) + "%"),
    money: (cents) => sign(new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(cents / 100)),
    moneyShort: (cents) => sign(new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 }).format(cents / 100)),
    signedMoney: (cents) => (cents > 0 ? "+" : "") + fmt.money(cents),
    num: (x, d = 1) => sign((x >= 0 ? "+" : "") + x.toFixed(d)),
  };

  /** Keypad input for an American price: digits and a sign, no decimals. */
  function keyPrice(current, key) {
    let s = current || "";
    if (key === "back") return s.slice(0, -1);
    if (key === "clear") return "";
    if (key === "sign") return s.startsWith("-") ? s.slice(1) : "-" + s;
    if (/^\d$/.test(key)) {
      const digits = s.replace("-", "");
      if (digits.length >= 5 || (digits === "" && key === "0")) return s;
      return s + key;
    }
    return s;
  }

  /** Keypad input for a dollar amount: digits and one dot, two decimals at most. */
  function keyMoney(current, key) {
    let s = current || "";
    if (key === "back") return s.slice(0, -1);
    if (key === "clear") return "";
    if (key === ".") return s.includes(".") ? s : (s === "" ? "0." : s + ".");
    if (/^\d$/.test(key)) {
      if (s.includes(".") && s.split(".")[1].length >= 2) return s;
      if (s.replace(".", "").length >= 7) return s;
      if (s === "0") return key;
      return s + key;
    }
    return s;
  }

  /** Keypad input for a Kalshi price in cents: 1 to 99. */
  function keyCents(current, key) {
    const s = current || "";
    if (key === "back") return s.slice(0, -1);
    if (key === "clear") return "";
    if (/^\d$/.test(key)) {
      if (s.length >= 2 || (s === "" && key === "0")) return s;
      return s + key;
    }
    return s;
  }
  const parseCentsPrice = (s) => (s ? parseInt(s, 10) / 100 : NaN);

  const parsePrice = (s) => (s && s !== "-" ? parseInt(s, 10) : NaN);
  const parseCents = (s) => (s ? Math.round(parseFloat(s) * 100) : 0);

  return {
    isPrice, decimal, implied, american, ev, kelly, overround, shinHome, clv,
    stakeFraction, evaluate, sideLine, marketGap, priceCheck,
    kalshiFee, contract, maxAsk, kalshiGame, MOVE_GAP, MAX_EDGE, MAX_SPREAD, kalshiSide, contractLine, SPORT_BAND, INDEX_BAND,
    propChance, propSide, propLine, propBest, PROP_MODEL_WEIGHT, PROP_GAP, PROP_MAX_FRAC,
    betProfitCents, ledgerStats, fmt, keyPrice, keyMoney, keyCents, parsePrice, parseCents, parseCentsPrice, PRICE_BAND,
  };
});
