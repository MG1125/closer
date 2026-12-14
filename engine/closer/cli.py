"""Command line.

    python -m closer.cli backtest NFL         # walk-forward backtest + summary
    python -m closer.cli data                 # refresh the raw history files
    python -m closer.cli feed [--live]        # backtest both sports, write feed/slate.json + feed/health.json
    python -m closer.cli live NBA --dry-run   # pull live odds (needs ODDS_API_KEY) and print best prices
    python -m closer.cli markets [--dry-run]  # Kalshi prices + options fair values -> web/markets.js
    python -m closer.cli props --train        # NBA points props: backtest + fit the model (once)
    python -m closer.cli props [--dry-run]    # price today's points lines -> web/props.js
"""
from __future__ import annotations

import argparse

import pandas as pd

from . import backtest, data, feed, live


def main(argv=None):
    ap = argparse.ArgumentParser(prog="closer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backtest")
    b.add_argument("sport", choices=["NFL", "NBA"])
    sub.add_parser("data")
    fd = sub.add_parser("feed")
    fd.add_argument("--live", action="store_true", help="merge current results (ESPN) and best prices (The Odds API)")
    lv = sub.add_parser("live")
    lv.add_argument("sport", choices=["NFL", "NBA"])
    lv.add_argument("--dry-run", action="store_true")
    mk = sub.add_parser("markets")
    mk.add_argument("--dry-run", action="store_true")
    mk.add_argument("--no-index", action="store_true")
    pr = sub.add_parser("props")
    pr.add_argument("--train", action="store_true", help="walk-forward backtest, then fit and save the props model")
    pr.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    pd.set_option("display.width", 200)
    if a.cmd == "backtest":
        rep = backtest.run(a.sport)
        print(backtest.summary_table(rep).round(4).to_string(index=False))
    elif a.cmd == "data":
        import urllib.request
        data.RAW.mkdir(parents=True, exist_ok=True)
        for name, url in data.SOURCES.items():
            urllib.request.urlretrieve(url, data.RAW / name)
            print("updated", name)
    elif a.cmd == "feed":
        out = feed.build(use_live=a.live)
        print(f"wrote {len(out['slate']['games'])} games to {feed.FEED}")
    elif a.cmd == "markets":
        from . import markets
        markets.main((["--dry-run"] if a.dry_run else []) + (["--no-index"] if a.no_index else []))
    elif a.cmd == "props":
        from . import props
        if a.train:
            meta = props.train()
            bt = meta["backtest"]
            print(f"trained {meta['version']} on {meta['train_seasons']}; backtest MAE {bt['mae_model']} vs last-10 {bt['mae_last10']},"
                  f" log loss {bt['logloss_model']} vs {bt['logloss_last10']} (coin flip {bt['logloss_coinflip']})")
        else:
            props.build(dry_run=a.dry_run)
    elif a.cmd == "live":
        df = live.fetch_odds(a.sport)
        print(df.to_string(index=False))


if __name__ == "__main__":
    main()
