# Closer

NFL and NBA moneylines priced against the closing line. A Python engine fits the models and
writes the data; a phone-first web app (same stack and look as Home Budget: plain HTML, CSS and
JS, no build step, Braun plus glass) shows it on iPhone and Mac.

## Web app (start here)

- **On the Mac now:** open `web/index.html` (double-click in Finder). Works with no server.
- **Live app:** GitHub Actions refreshes the data and publishes `web/` to GitHub Pages for free
  (`.github/workflows/refresh.yml`): a full run at 5:17 pm ET daily and 11:17 am ET Sundays
  (model, live odds, NBA points props, Kalshi; about 450 Odds API credits a month) and a free
  Kalshi-only run hourly while the stock market is open. Pushes publish code in Kalshi-only mode. One-time
  setup in the repo: Settings > Pages > Source: GitHub Actions, and a repository secret
  `ODDS_API_KEY`. Run it any time from Actions > refresh > Run workflow.
- **Other hosted copies of the page** (the Netlify site) read their data from the GitHub Pages
  copy (`<meta name="closer-data">` in `index.html`) and fall back to the files next to them, so
  they stay fresh without being republished. Opened from Finder, the page uses its own files.
- **By hand on the Mac:** `Refresh Markets.command`, `Refresh Props.command` and
  `Deploy Closer.command` still work; each Netlify publish costs 15 Netlify credits.
- **Player props:** `python -m closer.cli props --train` fits the NBA points model from 2010 to
  2024 box scores (already trained, in `engine/artifacts/`); `python -m closer.cli props` prices
  today's lines into `web/props.js`.
- **Tests:** `node --test web/tests/odds.test.js` (odds math, keypad input, ledger, formatting).
- **Screenshots:** `python scripts/shoot.py` renders iPhone-size light and dark screens.

| File | What it is |
|---|---|
| `web/index.html`, `styles.css` | Page and design system (tokens shared with Home Budget) |
| `web/app.js` | Slate, game sheet with the odds keypad, Markets, Props, Bets, Model, Ratings, Settings |
| `web/odds.js` | Pure math: de-vig, edge, Kelly, price check, ledger stats (unit tested) |
| `web/data.js` | Written by the engine on every feed build |
| `web/markets.js` | Kalshi prices and options fair values, written by `python -m closer.markets` |
| `web/props.js` | NBA points lines priced by the props model, written by `python -m closer.cli props` |
| `web/sw.js`, `manifest.webmanifest`, `icons/` | Home Screen app and offline shell |

Bets and settings are saved in the browser on each device; Export and Import in Settings move
them between devices.

### Kalshi and the Markets tab

Kalshi contracts pay $1 if the event happens, so the price in cents is the crowd's probability.
Closer adds Kalshi's fee (0.07 × P × (1 − P) per contract, scaled per series), turns the cost into
American odds and compares it with a fair value:

- **Games (Slate):** each game shows a Kalshi line with both teams' asks and their edge against the
  model. With *Count Kalshi in picks* on (Settings), a better Kalshi price can make a game a Bet.
  The price check keypad takes Kalshi cents too. Check that Kalshi offers sports where you are.
- **S&P 500 and Nasdaq 100 (Markets):** above/below and range contracts priced from the index
  options chain (SPXW and NDXP, via yfinance, the same source as ThetaDesk). The chance of
  finishing above X is the slope of call prices across strikes, read off a smoothed volatility
  smile, so the skew is included. Delta is not used: it overstates upside odds and misses skew.
  Hourly contracts scale the variance by trading time left (overnight counts as 90 minutes).
- **Centering:** options quotes are about 15 minutes delayed and Kalshi is live, so each event's
  options curve is shifted onto Kalshi's own midpoint. What's left is the shape (width and tails),
  which is where the longshot bias shows up.

`python -m closer.markets --dry-run` prints what it found without writing anything. It was built
against Kalshi's documented API and yfinance but couldn't be run live from the build machine, so do
a dry run on the Mac first.

```
closer/
├── engine/                 Python modeling engine
│   ├── closer/
│   │   ├── data.py         canonical game table from nflverse + NBA odds history
│   │   ├── odds.py         American/decimal, Shin / power / multiplicative de-vig, EV, Kelly
│   │   ├── ratings.py      Elo + full-covariance Kalman ratings (MLE-tuned, online, no lookahead)
│   │   ├── features.py     pre-game features: ratings, rest, form, QB changes, market
│   │   ├── diffusion.py    spread + total -> moneyline: random walk + key-number fields (Gibbs)
│   │   ├── models.py       market, Elo, Kalman, GBM, Stack (production), Residual GBM and
│   │   │                   Cross-market stack (challengers), Spread-implied (tracked signal)
│   │   ├── staking.py      bet selection, quarter Kelly, exposure caps, bankroll simulation
│   │   ├── backtest.py     walk-forward by season, bootstrap CIs, calibration, vig sensitivity
│   │   ├── live.py         The Odds API (best price across books) + ESPN results backfill
│   │   ├── feed.py         writes feed/slate.json + feed/health.json for the app
│   │   ├── markets.py      Kalshi prices + options implied fair values -> web/markets.js
│   │   └── cli.py
│   └── tests/              lookahead tests, odds math, live-client fixtures
├── feed/                   static JSON the app reads (host anywhere)
├── app/                    SwiftUI multiplatform app
│   ├── project.yml         XcodeGen spec
│   └── Closer/
│       ├── CloserApp.swift          app entry, tab shell, shared toolbar
│       ├── Models/                  Feed (Codable), Odds math, Bet (SwiftData)
│       ├── Services/FeedStore.swift URL → cache → bundled sample
│       ├── Theme/Glass.swift        glass cards, badges, probability bar, background
│       ├── Views/                   Slate, Game detail, Log bet, Bets, Model, Ratings, Settings
│       └── Resources/               sample slate.json + health.json (real Week 13–14 lines)
└── .github/workflows/feed.yml       daily rebuild → GitHub Pages
```

## Quick start on a Mac

```bash
cd ~/Developer/closer
bash setup_mac.sh 2>&1 | tee setup.log
```

Installs what is missing (Homebrew packages, Python venv), runs the tests, builds the feed,
generates the Xcode project and compile-checks the app for macOS and the iOS Simulator.

## Engine

```bash
cd engine
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q                       # 12 tests, including two lookahead checks
python -m closer.cli data                 # refresh history (nflverse, NBA odds DB)
python -m closer.cli backtest NFL         # walk-forward summary table
python -m closer.cli feed                 # history-only feed (NFL lines from nflverse)
export ODDS_API_KEY=...                   # free key at the-odds-api.com (500 requests/month)
python -m closer.cli live NBA             # print best prices across books
python -m closer.cli feed --live          # merge current results + live best prices
```

A full rebuild (tune, backtest both sports with 8 models each, write feed) takes about three
minutes on a laptop; the NBA spread model refits once per test season.

### Physics model

`diffusion.py` prices the moneyline from the spread and total. The final margin follows a
Gibbs distribution over integer margins: a Gaussian random-walk core whose width scales as
total^gamma, plus a fitted field at each key number (3, 7, 10, 14 in the NFL). The location is
solved per game so the spread bet is fair at its de-vigged juice. Fit by maximum likelihood
with exact gradients. In the backtest it ties the NFL moneyline market and shows +3.5% ROI at
closing prices on 519 bets (interval crosses zero); in the NBA it trails. The app shows its
price on every game and flags 2+ point disagreements with the moneyline.

**Untested live paths.** `live.py` was written against the documented response shapes of
The Odds API and ESPN's scoreboard and is covered by fixture tests, but the build
environment could not reach either service. Run `python -m closer.cli live NBA` once on
your Mac and sanity-check team abbreviations before trusting `feed --live`. The first
`--live` run backfills NBA results since January 2026 from ESPN, one request per day
(a couple of minutes).

## App

Option A, XcodeGen:

```bash
brew install xcodegen
cd app && xcodegen && open Closer.xcodeproj
```

Option B, by hand: Xcode → New Project → Multiplatform → App, name it `Closer`,
delete the generated `ContentView.swift` and `CloserApp.swift`, drag the `app/Closer`
folder in (Create groups, target checked), set deployment to iOS 26 / macOS 26, and on
the macOS side turn on App Sandbox → Outgoing Connections (Client).

The app runs on the bundled sample feed with no setup. To go live, host the `feed/`
folder (GitHub Pages via the included workflow, or `python -m http.server` from the
repo root on your Mac) and paste that URL into Settings → Feed.

### Screens

- **Slate**: games by day, model vs market bar, Pass or edge pill with stake, sport and edges-only filters.
- **Game**: model, market, ratings-only and challenger probabilities; fair prices; EV both sides;
  **Price check** to type any book's number and get EV and a Kelly stake; drivers; Log bet.
- **Bets**: SwiftData ledger. Long-press (or right-click) to grade, add the closing price, or delete.
  Summary shows record, profit, ROI, and average CLV.
- **Model**: verdict vs the closing line, leaderboard, log loss by season, calibration, price sensitivity, bankroll.
- **Ratings**: Kalman power ratings with ±1 sd.

## Publishing the feed (free)

1. Push this repo to GitHub.
2. Settings → Pages → Source: GitHub Actions.
3. Settings → Secrets → Actions: add `ODDS_API_KEY`.
4. Run the `feed` workflow once (Actions tab). It then runs daily.
5. In the app: Settings → Feed → `https://<you>.github.io/<repo>`.

## Responsible use

This is a decision and record-keeping tool. The backtest shows no reliable edge at closing
prices. Bet only what you can afford to lose. Ohio Problem Gambling Helpline: 1-800-589-9966.
