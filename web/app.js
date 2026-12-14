/* Closer: the app. Plain script; reads window.CLOSER_DATA (data.js, written by the engine)
   and window.Odds (odds.js). Bets and settings live in this browser's storage. */
(function () {
  "use strict";

  const O = window.Odds;
  const F = O.fmt;
  const DATA = window.CLOSER_DATA || null;
  // Kalshi prices and options fair values (markets.js, refreshed separately and more often).
  const MKT = window.CLOSER_MARKETS || null;
  // NBA player points lines and the props model's chances (props.js, written by `closer.cli props`).
  const PROPS = window.CLOSER_PROPS || null;
  // Single-file copy hosted on claude.ai: no downloads or service workers there.
  const EMBEDDED = !!window.CLOSER_EMBEDDED;
  const $ = (sel, el = document) => el.querySelector(sel);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ------------------------------------------------------------ storage

  const store = {
    get(key, fallback) {
      try { const v = localStorage.getItem(key); return v ? JSON.parse(v) : fallback; } catch (e) { return fallback; }
    },
    set(key, val) {
      try { localStorage.setItem(key, JSON.stringify(val)); return true; } catch (e) { return false; }
    },
  };
  const DEFAULT_PREFS = { bankrollCents: 100000, kellyMult: 0.25, minEV: 0.02, maxFrac: 0.03, solid: false, kalshi: true };
  let prefs = Object.assign({}, DEFAULT_PREFS, store.get("closer.prefs", {}));
  let bets = store.get("closer.bets", []);
  const savePrefs = () => store.set("closer.prefs", prefs);
  const saveBets = () => store.set("closer.bets", bets);
  try { navigator.storage && navigator.storage.persist && navigator.storage.persist(); } catch (e) { /* optional */ }

  const state = { view: "slate", sport: "All", edgesOnly: false, modelSport: null, ratingSport: null, betFilter: "All", mktFilter: "All" };

  // ------------------------------------------------------------- helpers

  function gameDate(g) {
    if (g.start.length > 10) return new Date(g.start);
    const [y, m, d] = g.start.split("-").map(Number);
    return new Date(y, m - 1, d);
  }
  const hasTime = (g) => g.start.length > 10;
  const kickoff = (g) => hasTime(g)
    ? gameDate(g).toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" })
    : gameDate(g).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
  const dayLabel = (d) => d.toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" });
  const gameById = (id) => DATA.slate.games.find((g) => g.id === id);
  const kellyLabel = () => ({ 0.1: "Tenth Kelly", 0.25: "Quarter Kelly", 0.5: "Half Kelly" }[prefs.kellyMult] || `${prefs.kellyMult}x Kelly`);
  const clock = (iso) => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  const mktAgeMin = () => (MKT ? (Date.now() - new Date(MKT.generated_at)) / 60000 : Infinity);
  const ageText = (m) => (m < 120 ? `${Math.round(m)} minutes` : m < 2880 ? `${Math.round(m / 60)} hours` : `${Math.round(m / 1440)} days`);
  const cents1 = (x) => (x * 100).toFixed(1) + "¢";
  const FLAG_TEXT = { moved: "moved", thin: "thin", check: "check" };
  const FLAG_HELP = {
    moved: "Kalshi's price is more than 5 points away from the model. The line has probably moved on news the model hasn't seen yet, so this isn't counted as a bet.",
    thin: "Kalshi's bid and ask are more than 4 cents apart (or one side has no bid), so the price isn't reliable enough to count.",
    check: "An edge above 25% almost always means a data problem, so it isn't counted. Check the price yourself.",
  };

  const svgEl = (w, h, inner, label) => `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label)}">${inner}</svg>`;

  // -------------------------------------------------------------- top bar

  function chipsFor(view) {
    if (view === "slate") {
      const sports = Array.from(new Set(DATA.slate.games.map((g) => g.sport))).sort();
      return {
        items: ["All", ...sports, "Edges"],
        selected: (x) => (x === "Edges" ? state.edgesOnly : x === state.sport),
        pick: (x) => { if (x === "Edges") state.edgesOnly = !state.edgesOnly; else state.sport = x; },
      };
    }
    if (view === "markets") {
      return {
        items: ["All", "Edges"],
        selected: (x) => (x === "Edges" ? !!state.mktEdges : x === state.mktFilter),
        pick: (x) => { if (x === "Edges") state.mktEdges = !state.mktEdges; else state.mktFilter = x; },
      };
    }
    if (view === "props") {
      return {
        items: ["All", "Edges"],
        selected: (x) => (x === "Edges" ? !!state.propEdges : x === "All" && !state.propEdges),
        pick: (x) => { state.propEdges = x === "Edges" ? !state.propEdges : false; },
      };
    }
    if (view === "bets") {
      return { items: ["All", "Open", "Settled"], selected: (x) => x === state.betFilter, pick: (x) => { state.betFilter = x; } };
    }
    const keys = view === "model" ? Object.keys(DATA.health.sports) : Object.keys(DATA.slate.ratings);
    const key = view === "model" ? "modelSport" : "ratingSport";
    if (!state[key] || !keys.includes(state[key])) state[key] = keys.includes("NFL") ? "NFL" : keys[0];
    return { items: keys, selected: (x) => x === state[key], pick: (x) => { state[key] = x; } };
  }

  function renderTopBar() {
    const c = chipsFor(state.view);
    $("#chips").innerHTML = c.items.map((x) =>
      `<button class="chip" type="button" role="tab" data-chip="${esc(x)}" aria-selected="${c.selected(x)}">${esc(x)}</button>`).join("");
    $("#chips").onclick = (ev) => {
      const b = ev.target.closest("[data-chip]");
      if (!b) return;
      c.pick(b.dataset.chip);
      render();
    };
  }

  // ---------------------------------------------------------------- slate

  function renderSlate() {
    const games = DATA.slate.games.filter((g) => state.sport === "All" || g.sport === state.sport);
    const evals = new Map(games.map((g) => [g.id, O.evaluate(g, prefs, MKT)]));
    const onKalshi = games.filter((g) => O.kalshiGame(g, MKT)).length;
    const edges = games.filter((g) => evals.get(g.id).side);
    const split = games.filter((g) => { const gap = O.marketGap(g); return gap !== null && Math.abs(gap) >= 0.02; });
    const shown = state.edgesOnly ? edges : games;
    const totalStake = edges.reduce((s, g) => s + evals.get(g.id).stakeCents, 0);
    const updated = new Date(DATA.slate.generated_at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

    let html = `<header class="head">
      <p class="head__label">Updated ${esc(updated)}</p>
      <p class="head__big amount">${edges.length ? `${edges.length} ${edges.length === 1 ? "bet" : "bets"}` : "No bets"}</p>
      <p class="head__line">${games.length} games priced against the market</p>
      <p class="head__line head__line--strong">${edges.length ? `Total stake ${F.money(totalStake)}` : `Nothing clears your ${F.pct(prefs.minEV)} edge bar`}</p>
      ${split.length ? `<p class="head__line warn">${split.length} where the spread and moneyline disagree</p>` : ""}
      <p class="head__line">${kellyLabel()} on ${F.moneyShort(prefs.bankrollCents)}</p>
      ${onKalshi ? `<p class="head__line ${mktAgeMin() > 90 ? "warn" : ""}">${onKalshi} also on Kalshi · prices from ${esc(clock(MKT.generated_at))}</p>` : ""}
      ${games.some((g) => g.book === "Consensus") ? `<p class="head__line warn">Sportsbook odds aren't live yet, so treat edges as a guide. "moved" means Kalshi disagrees with the model by more than 5 points.</p>` : ""}
    </header>`;

    if (!shown.length) {
      html += `<div class="card"><div class="empty"><p class="empty__title">${state.edgesOnly ? "No edges right now" : "No games"}</p>
        <p>${state.edgesOnly ? "Passing is a position. Check the Price check on any game when you see a better number." : "The feed has no upcoming games for this filter."}</p></div></div>`;
    }

    const byDay = new Map();
    for (const g of shown.slice().sort((a, b) => gameDate(a) - gameDate(b))) {
      const d = gameDate(g); const k = d.toDateString();
      if (!byDay.has(k)) byDay.set(k, { d, games: [] });
      byDay.get(k).games.push(g);
    }
    for (const { d, games: list } of byDay.values()) {
      html += `<section class="group"><h2 class="group__title">${esc(dayLabel(d))}</h2><ul class="card">`;
      html += `<li class="mt__legend" aria-hidden="true"><span>Team</span><span>Win</span><span>Fair</span><span>Book</span><span>Edge</span></li>`;
      for (const g of list) {
        const e = evals.get(g.id);
        const gap = O.marketGap(g);
        const badges = (gap !== null && Math.abs(gap) >= 0.02) ? `<span class="badge badge--warn">Markets split</span>` : "";
        const pick = e.side
          ? `<span class="badge badge--edge">Bet ${esc((e.side === "home" ? g.home : g.away).abbr)}${e.venue === "kalshi" ? " · Kalshi" : ""}</span>`
          : `<span class="badge">Pass</span>`;
        const line = (side) => {
          const t = side === "home" ? g.home : g.away;
          const L = O.sideLine(g, side, prefs);
          const cls = L.clears ? "pos" : L.edge > 0 ? "" : "neg";
          return `<span class="mt__row ${e.side === side && e.venue !== "kalshi" ? "is-pick" : ""}" aria-label="${esc(t.name)}: model ${F.pct(L.p, 1)}, fair ${F.odds(L.fair)}, book ${F.odds(L.book)}, edge ${F.signedPct(L.edge)}">
            <span class="mt__team">${esc(t.abbr)}</span><span>${F.pct(L.p, 1)}</span><span>${F.odds(L.fair)}</span>
            <span>${F.odds(L.book)}</span><span class="${cls}">${F.signedPct(L.edge)}</span></span>`;
        };
        html += `<li class="row"><button class="row__main game" type="button" data-game="${esc(g.id)}">
          <span class="game__top">
            <span class="row__text">
              <span class="row__name">${esc(g.away.name)} at ${esc(g.home.name)}</span>
              <span class="row__note">${badges}${esc(kickoff(g))}</span>
            </span>
            ${pick}
          </span>
          <span class="mt">${line("away")}${line("home")}${kalshiLine(g, e)}</span>
        </button></li>`;
      }
      html += `</ul></section>`;
    }
    html += `<p class="foot"><b>Win</b> is the model's chance. <b>Fair</b> is that chance as American odds. <b>Book</b> is the price you can get (${esc(DATA.slate.games[0] ? DATA.slate.games[0].book : "")}). <b>Edge</b> is what you'd make per $100 on average at that price.${onKalshi ? " The <b>Kalshi</b> line is each team's ask in cents with its edge after Kalshi's fee." : ""} Tap ? for the full walkthrough.</p>`;
    $("#view-slate").innerHTML = html;
  }

  /** One line under a game: each team's Kalshi ask in cents and its edge after the fee. */
  function kalshiLine(g, e) {
    const k = O.kalshiGame(g, MKT);
    if (!k) return "";
    const part = (side) => {
      const t = side === "home" ? g.home : g.away;
      const c = O.kalshiSide(g, side, k, prefs);
      if (!c) return `<span class="mt__k-team">${esc(t.abbr)} —</span>`;
      const pick = e.venue === "kalshi" && e.side === side;
      const edge = c.flag ? `<span class="flagged">${FLAG_TEXT[c.flag]}</span>` : `<span class="${c.clears ? "pos" : c.edge > 0 ? "" : "neg"}">${F.signedPct(c.edge)}</span>`;
      return `<span class="mt__k-team ${pick ? "is-pick" : ""}">${esc(t.abbr)} ${F.cents(c.ask)} ${edge}</span>`;
    };
    return `<span class="mt__k"><span class="mt__k-label">Kalshi</span>${part("away")}${part("home")}</span>`;
  }

  // ------------------------------------------------------------------ bets

  function renderBets() {
    const s = O.ledgerStats(bets);
    const list = bets.filter((b) => state.betFilter === "All" || (state.betFilter === "Open" ? b.result === "open" : b.result !== "open"))
      .slice().sort((a, b) => (b.placedAt || "").localeCompare(a.placedAt || ""));
    let html = `<header class="head">
      <p class="head__label">Profit, all bets</p>
      <p class="head__big amount ${s.profitCents > 0 ? "pos" : ""}">${s.profitCents === 0 ? F.money(0) : F.signedMoney(s.profitCents)}</p>
      <p class="head__line">Record ${s.won}–${s.lost}–${s.push} · ${s.open} open</p>
      <p class="head__line head__line--strong">ROI ${s.roi === null ? "—" : F.signedPct(s.roi)}</p>
      <p class="head__line">${s.avgClv === null ? "Add closing prices to track closing line value" :
        `Average CLV <span class="${s.avgClv > 0 ? "pos" : ""}">${F.signedPct(s.avgClv)}</span> · beat the close on ${F.pct(s.beatClose)} of ${s.clvCount}`}</p>
    </header>`;
    if (!list.length) {
      html += `<div class="card"><div class="empty"><p class="empty__title">${bets.length ? "Nothing here" : "No bets logged"}</p>
        <p>Open any game on the Slate, a contract on Markets or a player on Props, check the price, and tap Log bet. Add the closing price after kickoff to see if you beat the market.</p></div></div>`;
    } else {
      html += `<ul class="card">`;
      for (const b of list) {
        const profit = O.betProfitCents(b);
        const right = b.result === "open" ? F.money(b.stakeCents) : (profit === 0 ? F.money(0) : F.signedMoney(profit));
        const sub = O.isPrice(b.closing) ? `CLV ${F.signedPct(O.clv(b.price, b.closing))}` : (b.result === "open" ? "Open" : b.result[0].toUpperCase() + b.result.slice(1));
        const date = b.start ? new Date(b.start.length > 10 ? b.start : b.start + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "";
        html += `<li class="row"><button class="row__main" type="button" data-bet="${esc(b.id)}">
          <span class="row__text">
            <span class="row__name">${esc(b.team)} ${b.venue === "Kalshi" && b.cents ? F.cents(b.cents) : F.odds(b.price)}</span>
            <span class="row__note">${b.result === "won" ? '<span class="badge badge--win">Won</span>' : ""}${esc(b.sport)} · ${esc(b.matchup)}${b.venue === "Kalshi" ? " · Kalshi" : ""}${date ? " · " + esc(date) : ""}</span>
          </span>
          <span class="row__side">
            <span class="row__amount ${b.result === "won" ? "pos" : ""}">${right}</span>
            <span class="row__sub ${O.isPrice(b.closing) && O.clv(b.price, b.closing) > 0 ? "pos" : ""}">${esc(sub)}</span>
          </span>
        </button></li>`;
      }
      html += `</ul>`;
    }
    html += `<p class="foot">Bets are saved in this browser. Export them in Settings to move them to another device.</p>`;
    $("#view-bets").innerHTML = html;
  }

  // --------------------------------------------------------------- markets

  const etDay = (d) => d.toLocaleDateString("en-US", { timeZone: "America/New_York" });
  function eventTitle(e, short) {
    const at = new Date(e.settle);
    const day = etDay(at) === etDay(new Date()) ? "today" : etDay(at) === etDay(new Date(Date.now() + 864e5)) ? "tomorrow"
      : at.toLocaleDateString("en-US", { timeZone: "America/New_York", weekday: "short", month: "short", day: "numeric" });
    const t = at.toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" }).replace(":00", "");
    const name = short ? e.underlying.replace("Nasdaq 100", "Nasdaq") : e.underlying;
    return `${name}${e.kind === "range" ? " range" : ""} at ${t} ET ${day}`;
  }
  const findContract = (key) => {
    const [ev, ticker] = key.split("|");
    const e = MKT && MKT.index.find((x) => x.event === ev);
    return e ? { e, c: e.contracts.find((x) => x.ticker === ticker) } : {};
  };
  const lvl = (x) => (x == null ? "—" : Math.round(x).toLocaleString("en-US"));

  function renderMarkets() {
    const events = MKT && MKT.index ? MKT.index : [];
    let html = "";
    if (!MKT || !MKT.index || !MKT.index.length) {
      const notes = MKT && MKT.notes ? MKT.notes.slice(0, 3) : [];
      html = `<header class="head"><p class="head__label">Kalshi</p><p class="head__big amount">No prices yet</p>
        <p class="head__line">S&amp;P 500 and Nasdaq 100 contracts, priced from the options market</p></header>
        <div class="card"><div class="empty"><p class="empty__title">${MKT ? "Nothing came through last refresh" : "Not refreshed yet"}</p>
        <p>On your Mac, double click <b>Refresh Markets</b>. The hourly update fills this in once it runs.</p>
        ${notes.length ? `<p class="hint">${notes.map(esc).join("<br>")}</p>` : ""}</div></div>`;
      $("#view-markets").innerHTML = html;
      return;
    }
    const closed = events.filter((e) => e.options && e.options.source === "iv");
    const lines = events.filter((e) => !closed.includes(e))
      .map((e) => ({ e, rows: e.contracts.map((c) => ({ c, L: O.contractLine(c, e.fee_mult, prefs) })) }));
    const edges = lines.flatMap((x) => x.rows.filter((r) => r.L.best && r.L.best.clears));
    const n = edges.length;
    const total = edges.reduce((s2, r) => s2 + r.L.best.stakeCents, 0);
    const age = mktAgeMin();
    const centered = events.some((e) => e.options.centered);
    html += `<header class="head">
      <p class="head__label">Kalshi prices from ${esc(clock(MKT.generated_at))}</p>
      <p class="head__big amount">${n ? `${n} ${n === 1 ? "edge" : "edges"}` : "No edges"}</p>
      <p class="head__line">${lines.reduce((s2, x) => s2 + x.rows.length, 0)} contracts priced from the options market</p>
      <p class="head__line head__line--strong">${n ? `Total stake ${F.money(total)}` : `Nothing clears your ${F.pct(prefs.minEV)} edge bar after fees`}</p>
      <p class="head__line">${centered ? "Centered on Kalshi's midpoint, so the edge is in the shape: width and tails" : "Options quotes run about 15 minutes behind"}</p>
      ${age > 90 ? `<p class="head__line warn">These prices are ${ageText(age)} old. Refresh before trading.</p>` : ""}
    </header>`;
    for (const { e, rows } of lines) {
      const shown = state.mktEdges ? rows.filter((r) => r.L.best && r.L.best.clears) : rows;
      if (!shown.length) continue;
      const o = e.options;
      html += `<section class="group"><h2 class="group__title">${esc(eventTitle(e))}</h2><ul class="card">
        <li class="mt__legend mt__legend--c" aria-hidden="true"><span>Contract</span><span>Fair</span><span>Yes</span><span>No</span><span>Edge</span></li>`;
      for (const { c, L } of shown) {
        const b = L.best;
        const cls = b && b.clears ? "pos" : b && b.edge > 0 ? "" : "neg";
        html += `<li class="row"><button class="row__main ct" type="button" data-contract="${esc(e.event + "|" + c.ticker)}"
            aria-label="${esc(c.label)}: fair ${F.cents(c.p)}, yes ${F.cents(c.yes_ask)}, no ${F.cents(c.no_ask)}${b ? `, best ${L.side} ${F.signedPct(b.edge)}` : ""}">
          <span class="mt__row mt__row--c ${b && b.clears ? "is-pick" : ""}">
            <span class="mt__team">${esc(c.label)}</span><span>${F.cents(c.p)}</span>
            <span class="${L.side === "yes" ? "is-side" : ""}">${F.cents(c.yes_ask)}</span>
            <span class="${L.side === "no" ? "is-side" : ""}">${F.cents(c.no_ask)}</span>
            <span class="${L.flag ? "flagged" : cls}">${L.flag ? FLAG_TEXT[L.flag] : b ? F.signedPct(b.edge) : "—"}</span></span></button></li>`;
      }
      html += `</ul><p class="group__note">${o.centered
        ? `Options say ${lvl(o.median_raw)}, Kalshi's midpoint is ${lvl(o.median_kalshi)}; the options curve is shifted onto Kalshi's.`
        : `Options midpoint ${lvl(o.median_raw)}.`} Implied volatility ${F.pct(o.vol)}.${o.source === "iv" ? " Options market closed: using last quoted volatility." : ""}</p></section>`;
    }
    if (closed.length) html += `<p class="group__note">${[...new Set(closed.map((e) => e.underlying))].join(" and ")}: the options market was closed at the last refresh, so ${closed.length} ${closed.length === 1 ? "event isn't" : "events aren't"} priced. They fill in after 9:30 am ET.</p>`;
    if (state.mktEdges && !n) html += `<div class="card"><div class="empty"><p class="empty__title">No edges right now</p><p>Most contracts sit within the fee of fair. Check back after the next refresh.</p></div></div>`;
    html += `<p class="foot"><b>Fair</b> is the options market's chance, in cents. <b>Yes</b> and <b>No</b> are what Kalshi asks. <b>Edge</b> is for the better side (in bold) after Kalshi's fee. <b>thin</b> means Kalshi's bid and ask are too far apart to trust, <b>check</b> means an edge too big to be real. Tap a contract for the math.</p>`;
    $("#view-markets").innerHTML = html;
  }

  // ----------------------------------------------------------------- props

  const PROP_FLAG_HELP = {
    moved: "The books are more than 15 points away from the model. That is almost always injury, lineup or minutes news the model hasn't seen, so it isn't counted as a bet.",
    thin: "Only one book has this line, so there's no market price to check the model against. It isn't counted as a bet.",
  };
  const propKey = (g, p) => g.id + "|" + p.name;
  const findProp = (key) => {
    const i = key.indexOf("|");
    const g = PROPS && PROPS.games.find((x) => x.id === key.slice(0, i));
    return g ? { g, p: g.players.find((x) => x.name === key.slice(i + 1)) } : {};
  };
  const ptsLine = (x) => (Number.isInteger(x) ? String(x) : x.toFixed(1));
  const sideWord = (side, point) => `${side === "over" ? "Over" : "Under"} ${ptsLine(point)}`;
  const propsAgeMin = () => (PROPS ? (Date.now() - new Date(PROPS.generated_at)) / 60000 : Infinity);
  const tipoff = (g) => new Date(g.start).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" });

  function renderProps() {
    const games = PROPS && PROPS.games ? PROPS.games : [];
    if (!games.length) {
      $("#view-props").innerHTML = `<header class="head"><p class="head__label">NBA player points</p><p class="head__big amount">No lines yet</p>
        <p class="head__line">Points props priced by the props model, next to the books' over and under</p></header>
        <div class="card"><div class="empty"><p class="empty__title">${PROPS ? "Nothing came through last refresh" : "Not refreshed yet"}</p>
        <p>${PROPS && PROPS.note ? esc(PROPS.note) : "Props need The Odds API key on your Mac, then a refresh on a day with NBA games."}</p></div></div>`;
      return;
    }
    const rows = games.map((g) => ({ g, players: g.players.map((p) => ({ p, B: O.propBest(p, prefs) })) }));
    const picks = rows.flatMap((x) => x.players.filter((y) => y.B.pick));
    const n = picks.length;
    const total = picks.reduce((s2, y) => s2 + y.B.pick.best.stakeCents, 0);
    const age = propsAgeMin();
    let html = `<header class="head">
      <p class="head__label">NBA player points · lines from ${esc(clock(PROPS.generated_at))}</p>
      <p class="head__big amount">${n ? `${n} ${n === 1 ? "edge" : "edges"}` : "No edges"}</p>
      <p class="head__line">${rows.reduce((s2, x) => s2 + x.players.length, 0)} players across ${games.length} ${games.length === 1 ? "game" : "games"}</p>
      <p class="head__line head__line--strong">${n ? `Total stake ${F.money(total)}` : `Nothing clears your ${F.pct(prefs.minEV)} edge bar`}</p>
      <p class="head__line">Half model, half books. At most 1% of bankroll on one prop</p>
      ${age > 90 ? `<p class="head__line warn">These lines are ${ageText(age)} old. Lineups change fast, so refresh before betting.</p>` : ""}
    </header>`;
    for (const { g, players } of rows) {
      const shown = state.propEdges ? players.filter((y) => y.B.pick) : players;
      if (!shown.length) continue;
      html += `<section class="group"><h2 class="group__title">${esc(g.away)} at ${esc(g.home)} · ${esc(tipoff(g))} ET</h2><ul class="card">`;
      for (const { p, B } of shown) {
        const L = B.pick || B.main;
        const b = L.best;
        const right = b ? `${sideWord(L.side, L.point)} ${F.odds(b.am)}` : `Line ${ptsLine(L.point)}`;
        const sub = L.flag ? `<span class="flagged">${L.flag}</span>` : b ? `<span class="${b.clears ? "pos" : b.edge > 0 ? "" : "neg"}">${F.signedPct(b.edge)}</span>` : "—";
        html += `<li class="row"><button class="row__main" type="button" data-prop="${esc(propKey(g, p))}">
          <span class="row__text"><span class="row__name">${esc(p.name)}</span>
            <span class="row__note">Proj ${p.proj} · ${Math.round(p.min_recent)} min${p.missed ? ` · back from ${p.missed} out` : ""}</span></span>
          <span class="row__side"><span class="row__amount ${b && b.clears ? "pos" : ""}">${esc(right)}</span>
            <span class="row__sub">${sub}</span></span></button></li>`;
      }
      html += `</ul></section>`;
    }
    if (state.propEdges && !n) html += `<div class="card"><div class="empty"><p class="empty__title">No edges right now</p><p>Most lines sit inside the vig. Check back after the next refresh.</p></div></div>`;
    const bt = PROPS.model && PROPS.model.backtest;
    html += `<p class="foot"><b>Proj</b> is the model's expected points. The price is the best book on the better side, and the edge uses a chance that is half model and half the books' no-vig price. <b>moved</b> means the books disagree with the model by 15 points or more, usually injury news; <b>thin</b> means only one book has the line.${bt ? ` In ten seasons of testing, projections missed by ${bt.mae_model} points on average, against ${bt.mae_last10} for a last-10 average.` : ""}</p>`;
    $("#view-props").innerHTML = html;
  }

  function openProp(key) {
    const { g, p } = findProp(key);
    if (!p) return;
    const B0 = O.propBest(p, prefs);
    const start = B0.pick || B0.main;
    const ctx = { point: start.point, side: start.side || "over", target: "price", priceStr: "", stakeStr: "" };
    const lineAt = () => p.lines.find((l) => l.point === ctx.point) || p.lines[0];
    const listed = () => { const l = lineAt(); const x = ctx.side === "over" ? l.over : l.under; return x ? x.price : null; };
    const price = () => (ctx.priceStr ? O.parsePrice(ctx.priceStr) : listed());
    ctx.draw = () => {
      const l = lineAt();
      const L = O.propLine(l, prefs);
      const pWin = ctx.side === "over" ? L.pOver : L.pUnder;
      const pc = O.propSide(pWin, L.push, price(), prefs);
      const stakeCents = ctx.stakeStr ? O.parseCents(ctx.stakeStr) : (pc ? pc.stakeCents : 0);
      const live = 1 - L.push;
      const mO = l.p_over_model / live;
      const cell = (x) => (x ? `<span class="${x.clears ? "pos" : ""}">${F.signedPct(x.edge)}</span>` : "—");
      const display = ctx.target === "price" ? (price() ? F.odds(price()) : "—") : F.money(stakeCents);
      const empty = ctx.target === "price" ? !ctx.priceStr : !ctx.stakeStr;
      const minPrice = O.american(pWin / (1 + prefs.minEV - L.push));   // price where the edge equals your bar
      sheet.innerHTML = `<div class="grabber"></div>
        <div class="sheet__head"><div class="sheet__titles">
          <h2 class="sheet__title" id="sheet-title">${esc(p.name)} points</h2>
          <p class="sheet__sub">${esc(g.away)} at ${esc(g.home)} · ${esc(tipoff(g))} ET</p></div>${CLOSE_BTN}</div>
        <div class="well">
          <table class="ptable"><thead><tr><th>Line ${ptsLine(l.point)}</th><th>Over</th><th>Under</th></tr></thead><tbody>
            <tr><td>Model</td><td>${F.pct(mO, 1)}</td><td>${F.pct(1 - mO, 1)}</td></tr>
            <tr><td>Books, no vig</td><td>${typeof l.p_over_mkt === "number" ? F.pct(l.p_over_mkt, 1) : "—"}</td><td>${typeof l.p_over_mkt === "number" ? F.pct(1 - l.p_over_mkt, 1) : "—"}</td></tr>
            <tr class="is-main"><td>Chance used</td><td>${F.pct(L.pOver / live, 1)}</td><td>${F.pct(L.pUnder / live, 1)}</td></tr>
            <tr class="rule"><td>Best price</td><td>${l.over ? `${F.odds(l.over.price)} <small>${esc(l.over.book)}</small>` : "—"}</td><td>${l.under ? `${F.odds(l.under.price)} <small>${esc(l.under.book)}</small>` : "—"}</td></tr>
            <tr><td>Fair price</td><td>${L.over ? F.odds(L.over.fair) : "—"}</td><td>${L.under ? F.odds(L.under.fair) : "—"}</td></tr>
            <tr><td>Edge</td><td>${cell(L.over)}</td><td>${cell(L.under)}</td></tr>
          </tbody></table>
          ${L.flag ? `<p class="hint warn">${PROP_FLAG_HELP[L.flag]}</p>` : ""}
          <p class="hint">Projects ${p.proj} points from about ${Math.round(p.min_recent)} minutes a game lately${p.avg_l10 != null ? `; last 10 average ${p.avg_l10}` : ""}, ${p.games} games this season.${p.b2b ? " Second night of a back to back." : ""}${p.missed ? ` Back after missing ${p.missed} ${p.missed === 1 ? "game" : "games"}.` : ""}${L.push > 0.001 ? ` A whole-number line pushes ${F.pct(L.push, 0)} of the time; a push refunds the bet.` : ""}</p>
          <p class="hint">${l.books} ${l.books === 1 ? "book has" : "books have"} this line. The model doesn't know about today's injuries or lineup changes, so check the news first.</p>
        </div>
        ${p.lines.length > 1 ? `<p class="sheet__section">Other lines</p><div class="seg" role="radiogroup" aria-label="Line">
          ${p.lines.map((x) => `<button class="seg__opt" type="button" role="radio" data-point="${x.point}" aria-checked="${x.point === ctx.point}">${ptsLine(x.point)}</button>`).join("")}</div>` : ""}
        <p class="sheet__section">Price check</p>
        <div class="seg" role="radiogroup" aria-label="Side">
          <button class="seg__opt" type="button" role="radio" data-pside="over" aria-checked="${ctx.side === "over"}">Over ${ptsLine(l.point)}</button>
          <button class="seg__opt" type="button" role="radio" data-pside="under" aria-checked="${ctx.side === "under"}">Under ${ptsLine(l.point)}</button>
        </div>
        <div class="seg" role="radiogroup" aria-label="Keypad enters">
          <button class="seg__opt" type="button" role="radio" data-target="price" aria-checked="${ctx.target === "price"}">Book price</button>
          <button class="seg__opt" type="button" role="radio" data-target="stake" aria-checked="${ctx.target === "stake"}">Stake</button>
        </div>
        <div class="display"><span class="display__label">${ctx.target === "price" ? `${ctx.side === "over" ? "Over" : "Under"} price` : "Stake"}</span>
          <span class="display__value ${empty ? "is-empty" : ""}">${display}</span></div>
        ${pc ? `<div class="verdict"><span>Edge <b class="${pc.clears ? "pos" : ""}">${F.signedPct(pc.edge)}</b></span>
            <span>${L.flag ? "Check the news first" : pc.clears ? `Suggested <b>${F.money(pc.stakeCents)}</b>` : pc.edge > 0 ? "Below your edge bar" : "Pass at this price"}</span></div>
          <p class="hint">Bet the ${ctx.side} at ${F.odds(minPrice)} or better.</p>`
          : `<p class="hint">Enter an American price like −110 or +105.</p>`}
        ${keypad("Log<br>bet", !(pc && stakeCents > 0), ctx.target === "stake")}`;
    };
    ctx.onKey = (key) => {
      if (key === "save") return logBet();
      if (key === "noop") return;
      if (ctx.target === "price") ctx.priceStr = O.keyPrice(ctx.priceStr, key);
      else if (key !== "sign") ctx.stakeStr = O.keyMoney(ctx.stakeStr, key);
      ctx.draw();
    };
    function logBet() {
      const L = O.propLine(lineAt(), prefs);
      const pWin = ctx.side === "over" ? L.pOver : L.pUnder;
      const am = price();
      const pc = O.propSide(pWin, L.push, am, prefs);
      const stakeCents = ctx.stakeStr ? O.parseCents(ctx.stakeStr) : (pc ? pc.stakeCents : 0);
      if (!pc || stakeCents <= 0) return;
      const label = `${p.name} ${sideWord(ctx.side, ctx.point)} pts`;
      const book = ctx.priceStr ? "" : ((ctx.side === "over" ? lineAt().over : lineAt().under) || {}).book || "";
      const bet = {
        id: "b" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        gameId: g.id + "|" + p.name, sport: "NBA props", matchup: `${g.away} @ ${g.home}`, start: g.start,
        team: label, isHome: false, price: am, stakeCents, p: pWin, placedAt: new Date().toISOString(),
        closing: null, result: "open", venue: book || "book", prop: { player: p.name, side: ctx.side, point: ctx.point },
      };
      bets.push(bet); saveBets(); closeSheet();
      showUndo(`Logged ${label} ${F.odds(am)} for ${F.money(stakeCents)}`, () => { bets = bets.filter((x) => x.id !== bet.id); saveBets(); render(); });
      render();
    }
    sheet.onclick = (ev) => {
      const t = ev.target.closest("button");
      if (!t) return;
      if (t.dataset.act === "close") return closeSheet();
      if (t.dataset.point) { ctx.point = Number(t.dataset.point); ctx.priceStr = ""; return ctx.draw(); }
      if (t.dataset.pside) { ctx.side = t.dataset.pside; ctx.priceStr = ""; return ctx.draw(); }
      if (t.dataset.target) { ctx.target = t.dataset.target; return ctx.draw(); }
      if (t.dataset.key) ctx.onKey(t.dataset.key);
    };
    openSheet(ctx);
  }

  // ----------------------------------------------------------------- model

  const MODEL_NAMES = {
    market: "Market, no vig", elo: "Elo", kalman: "Kalman ratings", gbm_fund: "Fundamentals GBM",
    stack: "Stack (production)", resid_gbm: "Residual GBM", spread: "Spread model", xmkt: "Cross market stack",
  };

  function vigChart(h) {
    const v = h.vig_sensitivity;
    const W = 320, H = 190, x0 = 40, x1 = 312, y0 = 14, y1 = 150, lo = -25, hi = 20;
    const Y = (r) => y1 - ((r * 100 - lo) / (hi - lo)) * (y1 - y0);
    const step = (x1 - x0) / v.length;
    let s = "";
    for (const t of [-20, -10, 0, 10, 20]) {
      s += `<line x1="${x0}" x2="${x1}" y1="${Y(t / 100)}" y2="${Y(t / 100)}" style="stroke:${t === 0 ? "var(--ink-3)" : "var(--hairline)"}"/>`;
      s += `<text x="${x0 - 6}" y="${Y(t / 100) + 4}" text-anchor="end" font-size="10" style="fill:var(--ink-2)">${t > 0 ? "+" : ""}${t}%</text>`;
    }
    v.forEach((d, i) => {
      const cx = x0 + step * (i + 0.5);
      const pos = d.roi > 0;
      s += `<line x1="${cx}" x2="${cx}" y1="${Y(d.roi_lo)}" y2="${Y(d.roi_hi)}" style="stroke:var(--ink);stroke-width:2"/>`;
      s += `<line x1="${cx - 5}" x2="${cx + 5}" y1="${Y(d.roi_lo)}" y2="${Y(d.roi_lo)}" style="stroke:var(--ink);stroke-width:2"/>`;
      s += `<line x1="${cx - 5}" x2="${cx + 5}" y1="${Y(d.roi_hi)}" y2="${Y(d.roi_hi)}" style="stroke:var(--ink);stroke-width:2"/>`;
      s += `<circle cx="${cx}" cy="${Y(d.roi)}" r="5" style="fill:${pos ? "var(--paid)" : "var(--ink)"}"/>`;
      s += `<text x="${cx + 9}" y="${Y(d.roi) + 4}" font-size="11" font-weight="600" style="fill:var(--ink)">${F.signedPct(d.roi)}</text>`;
      s += `<text x="${cx}" y="${y1 + 18}" text-anchor="middle" font-size="11" style="fill:var(--ink)">${esc(d.label === "Close" ? "Actual" : d.label)}</text>`;
      s += `<text x="${cx}" y="${y1 + 32}" text-anchor="middle" font-size="10" style="fill:var(--ink-2)">${d.bets.toLocaleString()} bets</text>`;
    });
    return svgEl(W, H, s, "ROI by vig level with 95% intervals");
  }

  function calibrationChart(h) {
    const W = 320, H = 230, x0 = 36, x1 = 310, y0 = 10, y1 = 200;
    const X = (p) => x0 + p * (x1 - x0), Y = (p) => y1 - p * (y1 - y0);
    let s = "";
    for (const t of [0, 0.25, 0.5, 0.75, 1]) {
      s += `<line x1="${x0}" x2="${x1}" y1="${Y(t)}" y2="${Y(t)}" style="stroke:var(--hairline)"/>`;
      s += `<text x="${x0 - 6}" y="${Y(t) + 4}" text-anchor="end" font-size="10" style="fill:var(--ink-2)">${t * 100}%</text>`;
      s += `<text x="${X(t)}" y="${y1 + 16}" text-anchor="middle" font-size="10" style="fill:var(--ink-2)">${t * 100}%</text>`;
    }
    s += `<line x1="${X(0)}" y1="${Y(0)}" x2="${X(1)}" y2="${Y(1)}" style="stroke:var(--ink-3);stroke-dasharray:4 4"/>`;
    const maxN = Math.max(...h.calibration.map((b) => b.n));
    for (const b of h.calibration) {
      s += `<circle cx="${X(b.predicted)}" cy="${Y(b.actual)}" r="${3 + 6 * Math.sqrt(b.n / maxN)}" style="fill:var(--ink);fill-opacity:0.85"><title>Predicted ${F.pct(b.predicted)}, actual ${F.pct(b.actual)}, ${b.n} games</title></circle>`;
    }
    return svgEl(W, H, s, "Calibration: predicted versus actual win rate");
  }

  function keyNumberChart(d) {
    const W = 320, H = 170, x0 = 8, x1 = 312, y0 = 18, y1 = 130;
    const max = Math.max(...d.fields.map((f) => f.weight), 1.2);
    const Y = (w) => y1 - (w / max) * (y1 - y0);
    const bw = (x1 - x0) / d.fields.length;
    let s = `<line x1="${x0}" x2="${x1}" y1="${Y(1)}" y2="${Y(1)}" style="stroke:var(--ink-3);stroke-dasharray:3 3"/>`;
    d.fields.forEach((f, i) => {
      const x = x0 + i * bw + bw * 0.18, w = bw * 0.64, big = f.weight >= 1.5;
      s += `<rect x="${x}" y="${Y(f.weight)}" width="${w}" height="${y1 - Y(f.weight)}" rx="3" style="fill:${big ? "var(--ink)" : "var(--bar)"}"/>`;
      s += `<text x="${x + w / 2}" y="${Y(f.weight) - 4}" text-anchor="middle" font-size="10" font-weight="600" style="fill:var(--ink)">${f.weight.toFixed(1)}×</text>`;
      s += `<text x="${x + w / 2}" y="${y1 + 16}" text-anchor="middle" font-size="11" style="fill:var(--ink)">${f.margin}</text>`;
    });
    s += `<text x="${x1}" y="${y1 + 34}" text-anchor="end" font-size="10" style="fill:var(--ink-2)">final margin, points</text>`;
    return svgEl(W, H, s, "How much likelier each final margin is than a smooth random walk");
  }

  function renderModel() {
    const sport = state.modelSport;
    const h = DATA.health.sports[sport];
    const m = Object.fromEntries(h.models.map((x) => [x.name, x]));
    const st = m.stack;
    const verdict = st.delta_hi < 0 ? "Beats the close" : st.delta_lo > 0 ? "Trails the close" : "Ties the close";
    const d1k = (x) => F.num(x * 1000, 1);
    let html = `<h1 class="view-title">Model</h1>
      <div class="tiles">
        <div class="tile"><p class="tile__label">${esc(sport)} production model vs the closing line</p>
          <p class="tile__value">${verdict}</p>
          <p class="tile__sub">Log loss ${d1k(st.delta_vs_market)} thousandths, 95% from ${d1k(st.delta_lo)} to ${d1k(st.delta_hi)}</p></div>
        <div class="tile"><p class="tile__label">Games tested</p><p class="tile__value">${h.games.toLocaleString()}</p><p class="tile__sub">${h.seasons[0]} to ${h.seasons[1]}</p></div>
        <div class="tile"><p class="tile__label">ROI at the close</p><p class="tile__value">${st.roi === null ? "—" : F.signedPct(st.roi)}</p><p class="tile__sub">${st.bets} bets</p></div>
        <div class="tile"><p class="tile__label">Calibration error</p><p class="tile__value">${F.pct(st.ece, 1)}</p><p class="tile__sub">lower is better</p></div>
        <div class="tile"><p class="tile__label">Vig in the data</p><p class="tile__value">${F.pct(h.avg_overround, 1)}</p><p class="tile__sub">what you pay at the close</p></div>
      </div>
      <section class="panel"><h2 class="panel__title">Leaderboard</h2>
        <p class="panel__sub">Log loss minus the market, in thousandths. Negative beats it.</p>
        <table class="lb"><thead><tr><th>Model</th><th>vs market</th><th>ROI</th></tr></thead><tbody>
        ${h.models.slice().sort((a, b) => a.delta_vs_market - b.delta_vs_market).map((x) => `<tr class="${x.name === "stack" || x.name === "spread" ? "is-main" : ""}">
          <td>${esc(MODEL_NAMES[x.name] || x.name)}</td>
          <td class="${x.delta_hi < 0 ? "pos" : x.delta_lo > 0 ? "neg" : ""}">${x.name === "market" ? "—" : d1k(x.delta_vs_market)}</td>
          <td>${x.roi === null ? "—" : F.signedPct(x.roi)}${x.bets ? `<small>${x.bets.toLocaleString()} bets</small>` : ""}</td></tr>`).join("")}
        </tbody></table>
      </section>
      <section class="panel"><h2 class="panel__title">Price is the lever</h2>
        <p class="panel__sub">Production model ROI, with 95% intervals, if the same bets get a lower vig. Shopping several books gets you toward the right side.</p>
        ${vigChart(h)}
      </section>
      <section class="panel"><h2 class="panel__title">Calibration</h2>
        <p class="panel__sub">When the model says 70%, does that team win 70% of the time? Dots on the line mean yes.</p>
        ${calibrationChart(h)}
      </section>`;
    if (h.diffusion) {
      html += `<section class="panel"><h2 class="panel__title">Final margin key numbers</h2>
        <p class="panel__sub">How much likelier each margin is than a smooth random walk predicts. Dashed line is 1.0×.</p>
        ${keyNumberChart(h.diffusion)}
        <p class="panel__sub">Margins widen with the total as total<sup>${h.diffusion.gamma.toFixed(2)}</sup>; a pure random walk predicts 0.50.</p>
      </section>`;
    }
    html += `<p class="foot">Walk forward backtest against closing prices: every season was predicted only by models fit on earlier seasons. Past results don't guarantee future ones.</p>`;
    $("#view-model").innerHTML = html;
  }

  // --------------------------------------------------------------- ratings

  function renderRatings() {
    const t = DATA.slate.ratings[state.ratingSport];
    const span = Math.max(...t.teams.map((x) => Math.abs(x.rating) + x.sd), 1);
    const pos = (v) => 50 + (v / span) * 50;
    let html = `<h1 class="view-title">Ratings</h1>
      <header class="head" style="padding-top:0"><p class="head__line">Points better than an average team on a neutral field, with ±1 sd. As of ${esc(t.as_of)}, home edge ${F.num(t.home_edge_pts)} points.</p></header>
      <div class="card">`;
    t.teams.forEach((x, i) => {
      const a = pos(x.rating - x.sd), b = pos(x.rating + x.sd);
      html += `<div class="rating" aria-label="${i + 1}. ${esc(x.name)} ${F.num(x.rating)} points">
        <span class="rating__rank">${i + 1}</span><span class="rating__abbr">${esc(x.abbr)}</span>
        <span class="rating__track"><span class="rating__zero"></span>
          <span class="rating__sd" style="left:${a}%;width:${Math.max(b - a, 0.5)}%"></span>
          <span class="rating__pt" style="left:${pos(x.rating)}%"></span></span>
        <span class="rating__val">${F.num(x.rating)}</span></div>`;
    });
    html += `</div>`;
    $("#view-ratings").innerHTML = html;
  }

  // ----------------------------------------------------------------- sheet

  const sheet = $("#sheet"), scrim = $("#scrim");
  let sheetCtx = null;

  function openSheet(ctx) {
    sheetCtx = ctx;
    ctx.draw();
    sheet.hidden = false; scrim.hidden = false;
    requestAnimationFrame(() => { sheet.classList.add("is-open"); scrim.classList.add("is-open"); });
    sheet.focus();
  }
  function closeSheet() {
    sheet.classList.remove("is-open"); scrim.classList.remove("is-open");
    setTimeout(() => { if (!sheet.classList.contains("is-open")) { sheet.hidden = true; scrim.hidden = true; sheet.innerHTML = ""; } }, 300);
    sheetCtx = null;
  }
  scrim.addEventListener("click", closeSheet);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && sheetCtx) closeSheet();
    else if (sheetCtx && sheetCtx.onKey && /^[0-9.]$|^Backspace$|^-$/.test(e.key)) {
      sheetCtx.onKey(e.key === "Backspace" ? "back" : e.key === "-" ? "sign" : e.key);
    }
  });

  const CLOSE_BTN = `<button class="icon-btn" type="button" data-act="close" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>`;
  const BACK_KEY = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9l-5-6z"/><path d="M12 10l4 4M16 10l-4 4"/></svg>`;

  function keypad(saveLabel, saveDisabled, decimals) {
    const k = (label, key, cls = "") => `<button class="key ${cls}" type="button" data-key="${key}">${label}</button>`;
    return `<div class="keypad">
      ${k("7", "7")}${k("8", "8")}${k("9", "9")}${k(BACK_KEY, "back", "key--fn")}
      ${k("4", "4")}${k("5", "5")}${k("6", "6")}${k("±", "sign", "key--fn")}
      ${k("1", "1")}${k("2", "2")}${k("3", "3")}
      <button class="key key--save" type="button" data-key="save" ${saveDisabled ? "disabled" : ""}>${saveLabel}</button>
      ${k("C", "clear", "key--fn")}${k("0", "0")}${decimals ? k(".", ".") : `<span aria-hidden="true"></span>`}
    </div>`;
  }

  function openGame(id) {
    const g = gameById(id);
    const e0 = O.evaluate(g, prefs, MKT);
    const k = O.kalshiGame(g, MKT);
    const ctx = {
      side: e0.side || (g.p_model_home >= 0.5 ? "home" : "away"),
      target: e0.venue === "kalshi" ? "kalshi" : "price",     // what the keypad types into
      mode: e0.venue === "kalshi" ? "kalshi" : "book",        // which price the check uses
      priceStr: "",
      centsStr: "",
      stakeStr: "",
    };
    const mult = k ? k.mult : 1;
    const listed = () => (ctx.side === "home" ? g.ml_home : g.ml_away);
    const listedAsk = () => (k && k[ctx.side] && k[ctx.side].ask) || null;
    const ask = () => (ctx.centsStr ? O.parseCentsPrice(ctx.centsStr) : listedAsk());
    const price = () => {
      if (ctx.mode === "kalshi") { const a = ask(); return a > 0 && a < 1 ? O.american(a + O.kalshiFee(a, mult)) : NaN; }
      return ctx.priceStr ? O.parsePrice(ctx.priceStr) : listed();
    };

    ctx.draw = () => {
      const pc = O.priceCheck(g, ctx.side, price(), prefs);
      const stakeCents = ctx.stakeStr ? O.parseCents(ctx.stakeStr) : (pc.valid ? pc.stakeCents : 0);
      const team = ctx.side === "home" ? g.home : g.away;
      const gap = O.marketGap(g);
      const rows = [
        ["Model (stack)", g.p_model_home, "var(--ink)", true],
        ["Market, no vig", g.p_market_home, "var(--signal)"],
      ];
      if (typeof g.p_spread_home === "number") rows.push(["From spread and total", g.p_spread_home, "var(--warn)"]);
      if (typeof g.p_fundamentals_home === "number") rows.push(["Ratings only", g.p_fundamentals_home, "var(--ink-3)"]);
      const evCell = (x) => `<span class="${x > prefs.minEV ? "pos" : ""}">${F.signedPct(x)}</span>`;
      const spreadTxt = typeof g.spread_home === "number" ? ` · ${esc(g.home.abbr)} ${F.num(-g.spread_home)}` : "";
      const typed = O.parsePrice(ctx.priceStr);
      const a = ask();
      const display = ctx.target === "price"
        ? (!ctx.priceStr ? F.odds(listed()) : Number.isFinite(typed) ? F.odds(typed) : "−")
        : ctx.target === "kalshi" ? (a ? F.cents(a) : "—")
        : F.money(stakeCents);
      const displayEmpty = ctx.target === "price" ? !ctx.priceStr : ctx.target === "kalshi" ? !ctx.centsStr : !ctx.stakeStr;
      const kh = k && O.kalshiSide(g, "home", k, prefs), ka = k && O.kalshiSide(g, "away", k, prefs);
      const kRows = k ? `<tr class="rule"><td>Kalshi ask</td><td>${F.cents(k.away && k.away.ask)}</td><td>${F.cents(k.home && k.home.ask)}</td></tr>
            <tr><td>Kalshi after fee, as odds</td><td>${ka ? F.odds(ka.am) : "—"}</td><td>${kh ? F.odds(kh.am) : "—"}</td></tr>
            <tr><td>Edge on Kalshi</td><td>${ka ? evCell(ka.edge) : "—"}</td><td>${kh ? evCell(kh.edge) : "—"}</td></tr>` : "";
      const cheapest = O.maxAsk(pc.p, mult, prefs.minEV);

      sheet.innerHTML = `<div class="grabber"></div>
        <div class="sheet__head"><div class="sheet__titles">
          <h2 class="sheet__title" id="sheet-title">${esc(g.away.name)} at ${esc(g.home.name)}</h2>
          <p class="sheet__sub">${esc(g.sport)} · ${esc(kickoff(g))}${spreadTxt}</p></div>${CLOSE_BTN}</div>
        <div class="well">
          <div class="pbar" aria-hidden="true"><div class="pbar__model" style="width:${g.p_model_home * 100}%"></div>
            <div class="pbar__mkt" style="left:calc(${(1 - g.p_market_home) * 100}% - 1px)"></div></div>
          <div class="pbar__legend"><span>${esc(g.away.abbr)}</span><span>bar: model · tick: market</span><span>${esc(g.home.abbr)}</span></div>
          <table class="ptable"><thead><tr><th>Win probability</th><th>${esc(g.away.abbr)}</th><th>${esc(g.home.abbr)}</th></tr></thead><tbody>
            ${rows.map(([n, p, c, main]) => `<tr class="${main ? "is-main" : ""}"><td><span class="dot" style="background:${c}"></span>${n}</td><td>${F.pct(1 - p, 1)}</td><td>${F.pct(p, 1)}</td></tr>`).join("")}
            <tr class="rule"><td>Fair price</td><td>${F.odds(g.fair_ml_away)}</td><td>${F.odds(g.fair_ml_home)}</td></tr>
            <tr><td>Book (${esc(g.book)})</td><td>${F.odds(g.ml_away)}</td><td>${F.odds(g.ml_home)}</td></tr>
            <tr><td>Edge at the book</td><td>${evCell(g.ev_away)}</td><td>${evCell(g.ev_home)}</td></tr>
            ${kRows}
          </tbody></table>
          <p class="hint">Fair price is the model's win chance as odds. When the book pays more than fair, the edge is positive.</p>
          ${[ka, kh].some((x) => x && x.flag) ? `<p class="hint warn">${FLAG_HELP[(ka && ka.flag) || kh.flag]}</p>` : ""}
          ${k ? `<p class="hint">Kalshi quotes in cents: 57¢ means 57%. Its fee (at most 1.75¢ a contract) is added before the comparison. Prices from ${esc(clock(MKT.generated_at))}.</p>` : ""}
          <p class="hint">Vig on this line: ${F.pct(O.overround(g.ml_home, g.ml_away), 1)}${gap !== null && Math.abs(gap) >= 0.02 ? ` · <span class="warn">the spread market rates ${esc((gap > 0 ? g.home : g.away).abbr)} ${F.pct(Math.abs(gap), 1)} higher</span>` : ""}</p>
        </div>
        ${g.drivers && g.drivers.length ? `<p class="sheet__section">Why the model leans</p><div class="well"><ul class="drivers">
          ${g.drivers.map((d) => `<li><span>${esc(d.label)}${d.detail ? `<small>${esc(d.detail)}</small>` : ""}</span><span class="amount">${esc(d.value)}</span></li>`).join("")}
        </ul></div>` : ""}
        <p class="sheet__section">Price check</p>
        <div class="seg" role="radiogroup" aria-label="Side">
          <button class="seg__opt" type="button" role="radio" data-side="away" aria-checked="${ctx.side === "away"}">${esc(g.away.name)}</button>
          <button class="seg__opt" type="button" role="radio" data-side="home" aria-checked="${ctx.side === "home"}">${esc(g.home.name)}</button>
        </div>
        <div class="seg" role="radiogroup" aria-label="Keypad enters">
          <button class="seg__opt" type="button" role="radio" data-target="price" aria-checked="${ctx.target === "price"}">Book price</button>
          <button class="seg__opt" type="button" role="radio" data-target="kalshi" aria-checked="${ctx.target === "kalshi"}">Kalshi ¢</button>
          <button class="seg__opt" type="button" role="radio" data-target="stake" aria-checked="${ctx.target === "stake"}">Stake</button>
        </div>
        <div class="display"><span class="display__label">${ctx.target === "stake" ? "Stake" : ctx.target === "kalshi" ? esc(team.abbr) + " on Kalshi" : esc(team.abbr) + " price"}
          ${ctx.mode === "kalshi" && pc.valid ? `<small>${F.odds(price())} after fee</small>` : ""}</span>
          <span class="display__value ${displayEmpty ? "is-empty" : ""}">${display}</span></div>
        ${pc.valid ? `<div class="verdict"><span>Edge <b class="${pc.ev > prefs.minEV ? "pos" : ""}">${F.signedPct(pc.ev)}</b></span>
            <span>${pc.verdict === "bet" ? `Suggested <b>${F.money(pc.stakeCents)}</b>` : pc.verdict === "thin" ? "Below your edge bar" : "Pass at this price"}</span></div>
          <p class="hint">Model gives ${esc(team.abbr)} ${F.pct(pc.p, 1)}. ${ctx.mode === "kalshi"
            ? `On Kalshi, bet at ${Math.floor(cheapest * 100)}¢ or less (break even near ${Math.floor(O.maxAsk(pc.p, mult) * 100)}¢).`
            : `Break even at ${F.odds(pc.breakEven)}; bet at ${F.odds(pc.minPrice)} or better.`}</p>`
          : `<p class="hint">${ctx.mode === "kalshi" ? "Enter Kalshi's ask in cents, like 57." : "Enter an American price like −110 or +145."}</p>`}
        ${keypad("Log<br>bet", !(pc.valid && stakeCents > 0), ctx.target === "stake")}`;
    };

    ctx.onKey = (key) => {
      if (key === "save") return logBet();
      if (key === "noop") return;
      if (ctx.target === "price") ctx.priceStr = O.keyPrice(ctx.priceStr, key);
      else if (ctx.target === "kalshi") ctx.centsStr = O.keyCents(ctx.centsStr, key);
      else if (key !== "sign") ctx.stakeStr = O.keyMoney(ctx.stakeStr, key);
      ctx.draw();
    };

    function logBet() {
      const p = price();
      const pc = O.priceCheck(g, ctx.side, p, prefs);
      const stakeCents = ctx.stakeStr ? O.parseCents(ctx.stakeStr) : pc.stakeCents;
      if (!pc.valid || stakeCents <= 0) return;
      const team = ctx.side === "home" ? g.home : g.away;
      const bet = {
        id: "b" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        gameId: g.id, sport: g.sport, matchup: `${g.away.abbr} @ ${g.home.abbr}`, start: g.start,
        team: team.abbr, isHome: ctx.side === "home", price: p, stakeCents, p: pc.p,
        placedAt: new Date().toISOString(), closing: null, result: "open",
      };
      if (ctx.mode === "kalshi") Object.assign(bet, { venue: "Kalshi", cents: ask(), feeMult: mult });
      bets.push(bet);
      saveBets();
      closeSheet();
      showUndo(`Logged ${team.abbr} ${ctx.mode === "kalshi" ? F.cents(ask()) + " on Kalshi" : F.odds(p)} for ${F.money(stakeCents)}`, () => {
        bets = bets.filter((b) => b.id !== bet.id); saveBets(); render();
      });
      render();
    }

    sheet.onclick = (ev) => {
      const t = ev.target.closest("button");
      if (!t) return;
      if (t.dataset.act === "close") return closeSheet();
      if (t.dataset.side) { ctx.side = t.dataset.side; ctx.priceStr = ""; ctx.centsStr = ""; return ctx.draw(); }
      if (t.dataset.target) {
        ctx.target = t.dataset.target;
        if (ctx.target !== "stake") ctx.mode = ctx.target === "kalshi" ? "kalshi" : "book";
        return ctx.draw();
      }
      if (t.dataset.key) ctx.onKey(t.dataset.key);
    };
    openSheet(ctx);
  }

  function openBet(id) {
    const b = bets.find((x) => x.id === id);
    if (!b) return;
    const isK = b.venue === "Kalshi" && b.cents;
    const toPrice = (str) => {
      if (!isK) return O.parsePrice(str);
      const a = O.parseCentsPrice(str);
      return a > 0 && a < 1 ? O.american(a + O.kalshiFee(a, b.feeMult == null ? 1 : b.feeMult)) : NaN;
    };
    const ctx = { closingStr: isK ? (b.closingCents ? String(Math.round(b.closingCents * 100)) : "") : (O.isPrice(b.closing) ? String(b.closing) : "") };
    ctx.draw = () => {
      const c = toPrice(ctx.closingStr);
      const valid = O.isPrice(c);
      sheet.innerHTML = `<div class="grabber"></div>
        <div class="sheet__head"><div class="sheet__titles">
          <h2 class="sheet__title">${esc(b.team)} ${isK ? F.cents(b.cents) : F.odds(b.price)}</h2>
          <p class="sheet__sub">${esc(b.sport)} · ${esc(b.matchup)} · staked ${F.money(b.stakeCents)}</p></div>${CLOSE_BTN}</div>
        <p class="sheet__section">Result</p>
        <div class="seg" role="radiogroup" aria-label="Result">
          ${["open", "won", "lost", "push"].map((r) => `<button class="seg__opt" type="button" role="radio" data-result="${r}" aria-checked="${b.result === r}">${r[0].toUpperCase() + r.slice(1)}</button>`).join("")}
        </div>
        <p class="sheet__section">Closing price for ${esc(b.team)}</p>
        <div class="display"><span class="display__label">Close</span>
          <span class="display__value ${ctx.closingStr ? "" : "is-empty"}">${ctx.closingStr ? (isK ? ctx.closingStr + "¢" : valid ? F.odds(c) : ctx.closingStr) : "—"}</span></div>
        <p class="hint">${valid ? `Closing line value <b class="${O.clv(b.price, c) > 0 ? "pos" : ""}">${F.signedPct(O.clv(b.price, c))}</b>: ${O.clv(b.price, c) > 0 ? "you beat the close" : "the close was better"}.` : (isK ? "Kalshi's last ask for your side, in cents, before it closed. Beating it is the best early sign of real edge." : "The last price for your side before kickoff. Beating it is the best early sign of real edge.")}</p>
        ${keypad("Save", !(valid || ctx.closingStr === ""), false)}
        <button class="btn-plain" type="button" data-act="delete">Delete bet</button>`;
    };
    ctx.onKey = (key) => {
      if (key === "save") {
        b.closing = ctx.closingStr ? toPrice(ctx.closingStr) : null;
        if (isK) b.closingCents = ctx.closingStr ? O.parseCentsPrice(ctx.closingStr) : null;
        saveBets(); closeSheet(); render(); return;
      }
      if (key === "noop" || key === ".") return;
      ctx.closingStr = isK ? O.keyCents(ctx.closingStr, key) : O.keyPrice(ctx.closingStr, key);
      ctx.draw();
    };
    sheet.onclick = (ev) => {
      const t = ev.target.closest("button");
      if (!t) return;
      if (t.dataset.act === "close") return closeSheet();
      if (t.dataset.result) { b.result = t.dataset.result; saveBets(); render(); return ctx.draw(); }
      if (t.dataset.act === "delete") {
        const idx = bets.indexOf(b);
        bets.splice(idx, 1); saveBets(); closeSheet(); render();
        showUndo(`Deleted ${b.team} ${F.odds(b.price)}`, () => { bets.splice(idx, 0, b); saveBets(); render(); });
        return;
      }
      if (t.dataset.key) ctx.onKey(t.dataset.key);
    };
    openSheet(ctx);
  }

  function openContract(key) {
    const { e, c } = findContract(key);
    if (!c) return;
    const L0 = O.contractLine(c, e.fee_mult, prefs);
    const ctx = { side: L0.side || (c.p >= 0.5 ? "yes" : "no"), target: "price", centsStr: "", stakeStr: "" };
    const listedAsk = () => (ctx.side === "yes" ? c.yes_ask : c.no_ask);
    const ask = () => (ctx.centsStr ? O.parseCentsPrice(ctx.centsStr) : listedAsk());
    const pSide = () => (ctx.side === "yes" ? c.p : 1 - c.p);
    const what = c.type === "between" ? `finishes between ${lvl(c.lo)} and ${lvl(c.hi)}`
      : c.type && c.type.startsWith("less") ? `finishes below ${lvl(c.hi)}` : `finishes at or above ${lvl(c.lo)}`;
    ctx.draw = () => {
      const L = O.contractLine(c, e.fee_mult, prefs);
      const con = O.contract(pSide(), ask(), e.fee_mult, prefs);
      const stakeCents = ctx.stakeStr ? O.parseCents(ctx.stakeStr) : (con ? con.stakeCents : 0);
      const cell = (x) => (x ? `<span class="${x.clears ? "pos" : ""}">${F.signedPct(x.edge)}</span>` : "—");
      const o = e.options;
      const display = ctx.target === "price" ? (ask() ? F.cents(ask()) : "—") : F.money(stakeCents);
      const empty = ctx.target === "price" ? !ctx.centsStr : !ctx.stakeStr;
      sheet.innerHTML = `<div class="grabber"></div>
        <div class="sheet__head"><div class="sheet__titles">
          <h2 class="sheet__title" id="sheet-title">${esc(c.label)}</h2>
          <p class="sheet__sub">${esc(eventTitle(e))}</p></div>${CLOSE_BTN}</div>
        <div class="well">
          <table class="ptable"><thead><tr><th></th><th>Yes</th><th>No</th></tr></thead><tbody>
            <tr class="is-main"><td>Chance, from options</td><td>${F.pct(c.p, 1)}</td><td>${F.pct(1 - c.p, 1)}</td></tr>
            <tr class="rule"><td>Kalshi ask</td><td>${F.cents(c.yes_ask)}</td><td>${F.cents(c.no_ask)}</td></tr>
            <tr><td>Fee</td><td>${L.yes ? cents1(L.yes.fee) : "—"}</td><td>${L.no ? cents1(L.no.fee) : "—"}</td></tr>
            <tr><td>After fee, as odds</td><td>${L.yes ? F.odds(L.yes.am) : "—"}</td><td>${L.no ? F.odds(L.no.am) : "—"}</td></tr>
            <tr><td>Edge</td><td>${cell(L.yes)}</td><td>${cell(L.no)}</td></tr>
          </tbody></table>
          ${L.flag ? `<p class="hint warn">${FLAG_HELP[L.flag]}</p>` : ""}
          <p class="hint">The chance the ${esc(e.underlying)} ${what} comes from option prices: a call spread one point wide at a strike costs about the chance of finishing above it. That slope carries the skew, which delta misses.</p>
          <p class="hint">${o.centered ? `Shifted onto Kalshi's midpoint ${lvl(o.median_kalshi)} (options said ${lvl(o.median_raw)}), so this compares the shape of the two curves.` : `Options midpoint ${lvl(o.median_raw)}.`} Implied volatility ${F.pct(o.vol)}. Kalshi prices from ${esc(clock(MKT.generated_at))}.</p>
        </div>
        <p class="sheet__section">Price check</p>
        <div class="seg" role="radiogroup" aria-label="Side">
          <button class="seg__opt" type="button" role="radio" data-cside="yes" aria-checked="${ctx.side === "yes"}">Yes</button>
          <button class="seg__opt" type="button" role="radio" data-cside="no" aria-checked="${ctx.side === "no"}">No</button>
        </div>
        <div class="seg" role="radiogroup" aria-label="Keypad enters">
          <button class="seg__opt" type="button" role="radio" data-target="price" aria-checked="${ctx.target === "price"}">Kalshi ¢</button>
          <button class="seg__opt" type="button" role="radio" data-target="stake" aria-checked="${ctx.target === "stake"}">Stake</button>
        </div>
        <div class="display"><span class="display__label">${ctx.target === "price" ? (ctx.side === "yes" ? "Yes" : "No") + " ask" : "Stake"}
          ${con ? `<small>${F.odds(con.am)} after fee</small>` : ""}</span>
          <span class="display__value ${empty ? "is-empty" : ""}">${display}</span></div>
        ${con ? `<div class="verdict"><span>Edge <b class="${con.clears ? "pos" : ""}">${F.signedPct(con.edge)}</b></span>
            <span>${con.clears ? `Suggested <b>${F.money(con.stakeCents)}</b>` : con.edge > 0 ? "Below your edge bar" : "Pass at this price"}</span></div>
          <p class="hint">Fair for ${ctx.side === "yes" ? "Yes" : "No"} is ${F.cents(pSide())}. Bet at ${Math.floor(O.maxAsk(pSide(), e.fee_mult, prefs.minEV) * 100)}¢ or less.</p>`
          : `<p class="hint">Enter Kalshi's ask in cents, like 57.</p>`}
        ${keypad("Log<br>bet", !(con && stakeCents > 0), ctx.target === "stake")}`;
    };
    ctx.onKey = (key) => {
      if (key === "save") return logBet();
      if (key === "noop") return;
      if (ctx.target === "price") ctx.centsStr = O.keyCents(ctx.centsStr, key);
      else if (key !== "sign") ctx.stakeStr = O.keyMoney(ctx.stakeStr, key);
      ctx.draw();
    };
    function logBet() {
      const a = ask();
      const con = O.contract(pSide(), a, e.fee_mult, prefs);
      const stakeCents = ctx.stakeStr ? O.parseCents(ctx.stakeStr) : (con ? con.stakeCents : 0);
      if (!con || stakeCents <= 0) return;
      const label = `${ctx.side === "yes" ? "Yes" : "No"} ${c.label}`;
      const bet = {
        id: "b" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        gameId: c.ticker, sport: e.underlying.replace("Nasdaq 100", "Nasdaq"), matchup: `${e.kind === "range" ? "range " : ""}${new Date(e.settle).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric" })} ET`,
        start: e.settle, team: label, isHome: false, price: con.am, stakeCents, p: pSide(),
        placedAt: new Date().toISOString(), closing: null, result: "open", venue: "Kalshi", cents: a, feeMult: e.fee_mult,
      };
      bets.push(bet); saveBets(); closeSheet();
      showUndo(`Logged ${label} at ${F.cents(a)} for ${F.money(stakeCents)}`, () => { bets = bets.filter((x) => x.id !== bet.id); saveBets(); render(); });
      render();
    }
    sheet.onclick = (ev) => {
      const t = ev.target.closest("button");
      if (!t) return;
      if (t.dataset.act === "close") return closeSheet();
      if (t.dataset.cside) { ctx.side = t.dataset.cside; ctx.centsStr = ""; return ctx.draw(); }
      if (t.dataset.target) { ctx.target = t.dataset.target; return ctx.draw(); }
      if (t.dataset.key) ctx.onKey(t.dataset.key);
    };
    openSheet(ctx);
  }

  function openIntro() {
    const g = DATA.slate.games.slice().sort((a, b) => gameDate(a) - gameDate(b))[0];
    const fav = g && g.p_model_home >= 0.5 ? "home" : "away";
    const L = g ? O.sideLine(g, fav, prefs) : null;
    const team = g ? (fav === "home" ? g.home : g.away) : null;
    const other = g ? (fav === "home" ? g.away : g.home) : null;
    const per100 = L ? Math.abs(L.edge * 100).toFixed(2) : "";
    const step = (n, title, body) => `<div class="step"><span class="step__n">${n}</span><div><p class="step__title">${title}</p><p class="step__body">${body}</p></div></div>`;
    const ctx = {};
    ctx.draw = () => {
      sheet.innerHTML = `<div class="grabber"></div>
        <div class="sheet__head"><div class="sheet__titles"><h2 class="sheet__title">How Closer works</h2>
          <p class="sheet__sub">${g ? `Using ${esc(g.away.name)} at ${esc(g.home.name)}` : "The idea in four steps"}</p></div>${CLOSE_BTN}</div>
        <div class="well">
          ${step(1, "The model gives each team a win chance", g ? `${esc(team.abbr)} ${F.pct(L.p, 1)}, ${esc(other.abbr)} ${F.pct(1 - L.p, 1)}. It blends team ratings with what the betting market already knows.` : "")}
          ${step(2, "Turn the chance into fair odds", `Favorite: p ÷ (1 − p) × 100, as a minus price. Underdog: (1 − p) ÷ p × 100, as a plus price. ${g ? `${esc(team.abbr)} at ${F.pct(L.p, 1)} is ${F.odds(L.fair)}. ` : ""}73% is −270.`)}
          ${step(3, "Compare with the book", g ? `The book has ${esc(team.abbr)} at ${F.odds(L.book)}. ${L.edge > 0 ? "That pays more than fair" : "That pays less than fair"}, so the edge is ${F.signedPct(L.edge)}: about $${per100} ${L.edge > 0 ? "made" : "lost"} per $100 bet, on average.` : "")}
          ${step(4, "Bet only when the edge clears your bar", `A game says <b>Bet</b> when the edge is ${F.pct(prefs.minEV)} or more, sized at ${kellyLabel().replace(/^\w/, (c) => c.toLowerCase())} so no single game can sink you. Most games are a <b>Pass</b>: the closing line is hard to beat.`)}
        </div>
        <p class="sheet__section">Then</p>
        <div class="well">
          ${step("A", "Shop for a better number", "Open any game and type another sportsbook's price on the keypad. A better price can turn a Pass into a Bet.")}
          ${step("B", "Log it and add the closing price", "Bets tracks your record and whether you beat the final price before kickoff (CLV), the earliest sign of a real edge.")}
          ${step("C", "Markets split", "The spread and the moneyline imply win chances 2 percentage points or more apart. Worth a closer look, not a bet by itself.")}
          ${step("D", "Kalshi", "Kalshi quotes in cents: 57¢ means a 57% chance. Closer adds Kalshi's fee, turns the price into odds and compares it with the model, right under each game. The Markets tab does the same for S&amp;P 500 and Nasdaq contracts, with the options market as the fair price.")}
          ${step("E", "Player props", "The Props tab projects each NBA player's points from his minutes and scoring rate, then prices the over and under. The chance used is half model, half the books, and a prop never gets more than 1% of your bankroll.")}
        </div>
        <button class="btn-primary" type="button" data-act="close">Got it</button>`;
    };
    sheet.onclick = (ev) => {
      const t = ev.target.closest("button");
      if (t && t.dataset.act === "close") { store.set("closer.seenIntro", true); closeSheet(); }
    };
    openSheet(ctx);
  }

  function openSettings() {
    const ctx = {};
    const seg = (name, opts, cur, fmt) => `<div class="seg" role="radiogroup" aria-label="${name}">
      ${opts.map((o) => `<button class="seg__opt" type="button" role="radio" data-pref="${name}" data-val="${o}" aria-checked="${Math.abs(cur - o) < 1e-9}">${fmt(o)}</button>`).join("")}</div>`;
    ctx.draw = () => {
      const gen = DATA ? new Date(DATA.slate.generated_at).toLocaleString("en-US") : "—";
      sheet.innerHTML = `<div class="grabber"></div>
        <div class="sheet__head"><div class="sheet__titles"><h2 class="sheet__title">Settings</h2>
          <p class="sheet__sub">Saved in this browser</p></div>${CLOSE_BTN}</div>
        <div class="well">
          <div class="field"><label for="bankroll">Bankroll</label>
            <input id="bankroll" inputmode="decimal" value="${(prefs.bankrollCents / 100).toFixed(2)}" aria-label="Bankroll in dollars"></div>
        </div>
        <p class="sheet__section">Kelly fraction</p>${seg("kellyMult", [0.1, 0.25, 0.5], prefs.kellyMult, (o) => ({ 0.1: "Tenth", 0.25: "Quarter", 0.5: "Half" }[o]))}
        <p class="sheet__section">Minimum edge to bet</p>${seg("minEV", [0.01, 0.02, 0.03, 0.05], prefs.minEV, (o) => F.pct(o))}
        <p class="sheet__section">Most per game</p>${seg("maxFrac", [0.02, 0.03, 0.05], prefs.maxFrac, (o) => F.pct(o))}
        <div class="well" style="margin-top:12px">
          <button class="switch-row" type="button" role="switch" data-act="solid" aria-checked="${!!prefs.solid}">
            <span class="switch-row__text"><span class="switch-row__label">Solid surfaces</span>
            <span class="switch-row__sub">Turns the glass opaque</span></span><span class="switch"></span></button>
          <button class="switch-row" type="button" role="switch" data-act="kalshi" aria-checked="${prefs.kalshi !== false}">
            <span class="switch-row__text"><span class="switch-row__label">Count Kalshi in picks</span>
            <span class="switch-row__sub">A better Kalshi price can make a game a Bet. Check that Kalshi offers sports where you are.</span></span><span class="switch"></span></button>
        </div>
        <button class="btn-plain" type="button" data-act="export">${EMBEDDED ? "Copy bets" : "Export bets"}</button>
        <button class="btn-plain" type="button" data-act="import">Import bets</button>
        <input type="file" id="import-file" accept="application/json" hidden>
        <p class="foot">Data from ${esc(gen)}, engine ${esc(DATA ? DATA.slate.engine_version : "—")}. Quarter Kelly, a 2% edge bar and a 3% cap are the backtested defaults.
          ${MKT ? `Kalshi prices from ${esc(new Date(MKT.generated_at).toLocaleString("en-US"))}.` : ""}
          Closer is a decision tool, not a guarantee. Bet only what you can afford to lose. Problem gambling help: 1-800-GAMBLER.</p>`;
      const input = $("#bankroll");
      input.onchange = () => {
        const v = Math.round(parseFloat(input.value.replace(/[^0-9.]/g, "")) * 100);
        if (v > 0) { prefs.bankrollCents = v; savePrefs(); render(); }
        input.value = (prefs.bankrollCents / 100).toFixed(2);
      };
      $("#import-file").onchange = async (ev) => {
        const file = ev.target.files[0];
        if (!file) return;
        try {
          const incoming = JSON.parse(await file.text());
          const list = Array.isArray(incoming) ? incoming : incoming.bets;
          const known = new Set(bets.map((b) => b.id));
          const added = list.filter((b) => b && b.id && O.isPrice(b.price) && !known.has(b.id));
          bets = bets.concat(added); saveBets(); render();
          showUndo(`Imported ${added.length} ${added.length === 1 ? "bet" : "bets"}`, null);
        } catch (e) { showUndo("That file isn't a Closer backup", null); }
      };
    };
    sheet.onclick = (ev) => {
      const t = ev.target.closest("button");
      if (!t) return;
      if (t.dataset.act === "close") return closeSheet();
      if (t.dataset.pref) { prefs[t.dataset.pref] = parseFloat(t.dataset.val); savePrefs(); render(); return ctx.draw(); }
      if (t.dataset.act === "solid") { prefs.solid = !prefs.solid; savePrefs(); applySolid(); return ctx.draw(); }
      if (t.dataset.act === "kalshi") { prefs.kalshi = prefs.kalshi === false; savePrefs(); render(); return ctx.draw(); }
      if (t.dataset.act === "export" && EMBEDDED) {
        const text = JSON.stringify({ app: "closer", version: 1, bets });
        Promise.resolve().then(() => navigator.clipboard.writeText(text))
          .then(() => showUndo(`Copied ${bets.length} ${bets.length === 1 ? "bet" : "bets"}. Paste into a .json file to import elsewhere.`, null))
          .catch(() => showUndo("Copy isn't allowed here", null));
        return;
      }
      if (t.dataset.act === "export") {
        const blob = new Blob([JSON.stringify({ app: "closer", version: 1, bets }, null, 1)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `closer-bets-${new Date().toISOString().slice(0, 10)}.json`;
        document.body.appendChild(a); a.click(); a.remove();
        return;
      }
      if (t.dataset.act === "import") $("#import-file").click();
    };
    openSheet(ctx);
  }

  // ------------------------------------------------------------------ undo

  let undoTimer = null;
  function showUndo(text, undo) {
    const bar = $("#undo-bar");
    $("#undo-text").textContent = text;
    $("#undo-btn").hidden = !undo;
    $("#undo-btn").onclick = () => { if (undo) undo(); bar.hidden = true; };
    bar.hidden = false;
    clearTimeout(undoTimer);
    undoTimer = setTimeout(() => { bar.hidden = true; }, 6000);
  }

  // ---------------------------------------------------------------- render

  function applySolid() {
    if (prefs.solid) document.documentElement.dataset.solid = ""; else delete document.documentElement.dataset.solid;
  }

  function render() {
    for (const v of ["slate", "markets", "props", "bets", "model", "ratings"]) $("#view-" + v).hidden = v !== state.view;
    document.querySelectorAll(".tab").forEach((t) => {
      if (t.dataset.view === state.view) t.setAttribute("aria-current", "page"); else t.removeAttribute("aria-current");
    });
    renderTopBar();
    ({ slate: renderSlate, markets: renderMarkets, props: renderProps, bets: renderBets, model: renderModel, ratings: renderRatings })[state.view]();
  }

  function boot() {
    applySolid();
    if (!DATA) {
      $("#app").innerHTML = `<div class="card"><div class="empty"><p class="empty__title">No data yet</p>
        <p>Run <b>python -m closer.cli feed</b> in the engine folder. It writes web/data.js.</p></div></div>`;
      return;
    }
    $("#tab-bar").onclick = (ev) => {
      const t = ev.target.closest(".tab");
      if (!t) return;
      state.view = t.dataset.view;
      window.scrollTo(0, 0);
      render();
    };
    $("#app").addEventListener("click", (ev) => {
      const g = ev.target.closest("[data-game]");
      if (g) return openGame(g.dataset.game);
      const b = ev.target.closest("[data-bet]");
      if (b) return openBet(b.dataset.bet);
      const c = ev.target.closest("[data-contract]");
      if (c) return openContract(c.dataset.contract);
      const pr = ev.target.closest("[data-prop]");
      if (pr) return openProp(pr.dataset.prop);
    });
    $("#open-settings").onclick = openSettings;
    $("#open-help").onclick = openIntro;

    // Tab bar shrinks to a compact capsule while scrolling down.
    let lastY = window.scrollY;
    window.addEventListener("scroll", () => {
      const y = window.scrollY;
      if (Math.abs(y - lastY) < 6) return;
      $("#tab-bar").classList.toggle("is-compact", y > lastY && y > 40);
      lastY = y;
    }, { passive: true });

    render();
    if (!store.get("closer.seenIntro", false)) setTimeout(openIntro, 400);

    if (!EMBEDDED && "serviceWorker" in navigator && location.protocol.startsWith("http")) {
      navigator.serviceWorker.register("sw.js").catch(() => {});
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
