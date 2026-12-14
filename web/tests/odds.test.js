// Unit tests for web/odds.js. Run: node --test web/tests
const test = require("node:test");
const assert = require("node:assert/strict");
const O = require("../odds.js");

const close = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) <= tol, `${a} vs ${b}`);
const prefs = { minEV: 0.02, kellyMult: 0.25, maxFrac: 0.03, bankrollCents: 100000 };

test("american and decimal agree", () => {
  for (const am of [-500, -110, 100, 150, 900]) close(O.american(O.implied(am)), am, 1);
  close(O.decimal(-110), 1 + 100 / 110);
  close(O.decimal(150), 2.5);
});

test("Shin de-vig: symmetric, ordered, matches the Python engine", () => {
  close(O.shinHome(-110, -110), 0.5, 1e-9);
  assert.ok(O.shinHome(-300, 250) > 0.5);
  // Value from engine/closer/odds.py devig_shin(-300, 250).
  close(O.shinHome(-300, 250), 0.73214, 5e-5);
});

test("EV and Kelly", () => {
  close(O.ev(0.5, 100), 0);
  close(O.ev(0.55, 100), 0.1);
  close(O.kelly(0.55, 100), 0.1);
  assert.equal(O.kelly(0.4, 100), 0);
});

test("evaluate picks the side over the bar and caps the stake", () => {
  const g = { p_model_home: 0.6, ml_home: 110, ml_away: -130, p_market_home: 0.5 };
  const e = O.evaluate(g, prefs);
  assert.equal(e.side, "home");
  assert.equal(e.price, 110);
  close(e.ev, 0.6 * 2.1 - 1);
  assert.ok(e.frac <= prefs.maxFrac);
  assert.equal(e.stakeCents, Math.round(e.frac * 100000));
});

test("evaluate passes when nothing clears the bar or the price is out of band", () => {
  const g = { p_model_home: 0.5, ml_home: -110, ml_away: -110 };
  assert.equal(O.evaluate(g, prefs).side, null);
  const longshot = { p_model_home: 0.2, ml_home: 600, ml_away: -900 };
  assert.equal(O.evaluate(longshot, prefs).side, null);
});

test("price check gives break-even and minimum price", () => {
  const g = { p_model_home: 0.55, ml_home: -110, ml_away: -110 };
  const pc = O.priceCheck(g, "home", 105, prefs);
  assert.equal(pc.valid, true);
  assert.equal(pc.verdict, "bet");
  assert.equal(pc.breakEven, O.american(0.55));
  assert.ok(pc.minPrice < 0 || pc.minPrice > 0);
  assert.equal(O.priceCheck(g, "home", 50, prefs).valid, false);
});

test("ledger stats in cents", () => {
  const bets = [
    { price: 150, stakeCents: 1000, result: "won", closing: 130 },
    { price: -110, stakeCents: 1100, result: "lost", closing: -120 },
    { price: 120, stakeCents: 500, result: "push", closing: null },
    { price: 200, stakeCents: 500, result: "open", closing: null },
  ];
  const s = O.ledgerStats(bets);
  assert.deepEqual([s.won, s.lost, s.push, s.open], [1, 1, 1, 1]);
  assert.equal(s.profitCents, 1500 - 1100);
  assert.equal(s.stakedCents, 2100);
  close(s.roi, 400 / 2100);
  assert.equal(s.clvCount, 2);
  assert.ok(s.avgClv > 0);
});

test("keypad input for prices and money", () => {
  let s = "";
  for (const k of ["1", "4", "5", "sign"]) s = O.keyPrice(s, k);
  assert.equal(s, "-145");
  assert.equal(O.parsePrice(s), -145);
  assert.equal(O.keyPrice("", "0"), "");
  let m = "";
  for (const k of ["2", "5", ".", "5", "0", "9"]) m = O.keyMoney(m, k);
  assert.equal(m, "25.50");
  assert.equal(O.parseCents(m), 2550);
});

test("formatting uses a true minus sign", () => {
  assert.equal(O.fmt.odds(-110), "−110");
  assert.equal(O.fmt.odds(150), "+150");
  assert.equal(O.fmt.signedPct(-0.045), "−4.5%");
  assert.equal(O.fmt.money(-1100), "−$11.00");
});

test("win chance to fair odds, the hand method (73% is -270)", () => {
  assert.equal(O.american(0.73), -270);
  assert.equal(O.american(0.27), 270);
  const g = { p_model_home: 0.73, ml_home: -250, ml_away: 210 };
  const home = O.sideLine(g, "home", prefs);
  assert.equal(home.fair, -270);
  assert.equal(home.book, -250);
  assert.ok(home.edge > 0);                 // book pays more than fair
  const away = O.sideLine(g, "away", prefs);
  assert.equal(away.fair, 270);
  assert.ok(away.edge < 0);                 // +210 pays less than the fair +270
  close(home.p + away.p, 1);
});

test("Kalshi fee and a contract's edge after the fee", () => {
  close(O.kalshiFee(0.5), 0.0175);                 // 1.75 cents at 50 cents
  close(O.kalshiFee(0.5, 0.5), 0.00875);           // index markets have run at half
  const c = O.contract(0.6, 0.55, 1, prefs);       // model 60%, ask 55 cents
  close(c.cost, 0.55 + 0.07 * 0.55 * 0.45);
  close(c.edge, 0.6 / c.cost - 1);
  assert.ok(c.edge > 0.05 && c.clears && c.frac <= prefs.maxFrac);
  assert.equal(c.am, O.american(c.cost));          // cents after fee, as American odds
  assert.equal(O.contract(0.6, 0, 1, prefs), null);
  // a 3 cent longshot is outside the band even with a big edge on paper
  assert.equal(O.contract(0.06, 0.03, 1, prefs).clears, false);
});

test("Kalshi game prices match by teams and date, and can become the pick", () => {
  const game = { sport: "NFL", start: "2026-12-14T13:00:00-05:00", home: { abbr: "JAX" }, away: { abbr: "PIT" },
    p_model_home: 0.735, ml_home: -317, ml_away: 257 };
  const markets = { games: [
    { sport: "NFL", date: "2026-12-14", fee_mult: 1, event: "E1", teams: { JAX: { bid: 0.69, ask: 0.70 }, PIT: { bid: 0.30, ask: 0.31 } } },
    { sport: "NBA", date: "2026-12-14", fee_mult: 1, event: "E2", teams: { JAX: { ask: 0.1 }, PIT: { ask: 0.1 } } },
  ] };
  const k = O.kalshiGame(game, markets);
  assert.equal(k.event, "E1");
  assert.equal(O.evaluate(game, prefs).side, null);            // the book alone: pass
  const e = O.evaluate(game, prefs, markets);                  // 70 cents beats -317 for JAX
  assert.equal(e.side, "home"); assert.equal(e.venue, "kalshi"); assert.ok(e.ev > prefs.minEV);
  assert.equal(O.evaluate(game, Object.assign({}, prefs, { kalshi: false }), markets).side, null);
  assert.equal(O.kalshiGame(Object.assign({}, game, { start: "2026-12-20" }), markets), null);
});

test("index contract picks the better side", () => {
  const line = O.contractLine({ p: 0.3, yes_bid: 0.37, yes_ask: 0.4, no_bid: 0.6, no_ask: 0.62 }, 0.5, prefs);
  assert.equal(line.side, "no");                   // 70% for 62 cents plus fee
  assert.ok(line.no.edge > 0 && line.yes.edge < 0);
  assert.equal(O.keyCents("5", "7"), "57"); assert.equal(O.keyCents("57", "1"), "57"); assert.equal(O.keyCents("", "0"), "");
  assert.equal(O.fmt.cents(0.57), "57¢");
  const a = O.maxAsk(0.6, 1, 0);                     // the ask where the edge is exactly zero
  close(O.contract(0.6, a, 1, prefs).edge, 0, 1e-12);
});

test("safety checks: stale lines, thin books and absurd edges never become bets", () => {
  const game = { sport: "NFL", start: "2026-12-13T13:00:00-05:00", home: { abbr: "CLE" }, away: { abbr: "ATL" },
    p_model_home: 0.502, ml_home: -115, ml_away: -102 };
  const markets = { games: [{ sport: "NFL", date: "2026-12-13", fee_mult: 1, event: "E", teams: { CLE: { bid: 0.62, ask: 0.63 }, ATL: { bid: 0.37, ask: 0.38 } } }] };
  const k = O.kalshiGame(game, markets);
  const atl = O.kalshiSide(game, "away", k, prefs);
  assert.ok(atl.edge > 0.2); assert.equal(atl.flag, "moved"); assert.equal(atl.clears, false);
  assert.equal(O.evaluate(game, prefs, markets).side, null);
  // wide Kalshi book: 6 cents between bid and ask
  const thin = O.contractLine({ p: 0.74, yes_bid: 0.62, yes_ask: 0.68, no_bid: 0.32, no_ask: 0.38 }, 1, prefs);
  assert.equal(thin.flag, "thin"); assert.equal(thin.best.clears, false);
  // tight book but an edge too good to be true
  const wild = O.contractLine({ p: 0.68, yes_bid: 0.10, yes_ask: 0.11, no_bid: 0.89, no_ask: 0.9 }, 1, prefs);
  assert.equal(wild.flag, "check"); assert.equal(wild.best.clears, false);
});

test("props: blend is half model, half market in log odds; no market means model only", () => {
  close(O.propChance(0.6, 0, null), 0.6);
  close(O.propChance(0.5, 0, 0.5), 0.5);
  const p = O.propChance(0.6, 0, 0.5);
  assert.ok(p > 0.5 && p < 0.6);
  // Symmetric in log odds: 0.6 model and 0.4 market land at 0.5.
  close(O.propChance(0.6, 0, 0.4), 0.5, 1e-9);
  // A push chance stays out of the blend and is scaled back in.
  close(O.propChance(0.45, 0.1, 0.5), O.propChance(0.5, 0, 0.5) * 0.9, 1e-9);
});

test("props: EV counts a push as a refund, and the stake is capped at 1%", () => {
  const s = O.propSide(0.5, 0.1, -110, prefs);
  close(s.edge, 0.5 * O.decimal(-110) + 0.1 - 1);
  const big = O.propSide(0.7, 0, 100, prefs);
  assert.ok(big.clears);
  close(big.frac, 0.01);                                  // quarter Kelly would be 10%; props cap at 1%
  assert.equal(O.propSide(0.5, 0, 0, prefs), null);
});

test("props: flags for a big model-vs-books gap or a single book zero the stake", () => {
  const base = { point: 24.5, books: 3, push: 0, over: { price: -110, book: "DK" }, under: { price: -110, book: "FD" } };
  const ok = O.propLine({ ...base, p_over_model: 0.6, p_over_mkt: 0.5 }, prefs);
  assert.equal(ok.flag, null);
  assert.equal(ok.side, "over");
  assert.ok(ok.best.clears && ok.best.stakeCents > 0);
  const moved = O.propLine({ ...base, p_over_model: 0.75, p_over_mkt: 0.5 }, prefs);
  assert.equal(moved.flag, "moved");
  assert.equal(moved.best.stakeCents, 0);
  const thin = O.propLine({ ...base, books: 1, p_over_model: 0.6, p_over_mkt: 0.5 }, prefs);
  assert.equal(thin.flag, "thin");
  assert.equal(thin.best.clears, false);
});

test("props: best line across points prefers one that clears", () => {
  const player = { main: 25.5, lines: [
    { point: 25.5, books: 4, push: 0, p_over_model: 0.52, p_over_mkt: 0.5, over: { price: -115, book: "A" }, under: { price: -105, book: "B" } },
    { point: 23.5, books: 2, push: 0, p_over_model: 0.66, p_over_mkt: 0.6, over: { price: -105, book: "C" }, under: { price: -125, book: "D" } },
  ] };
  const B = O.propBest(player, prefs);
  assert.equal(B.main.point, 25.5);
  assert.ok(B.pick && B.pick.point === 23.5 && B.pick.side === "over");
});
