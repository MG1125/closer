"""iPhone-size screenshots of the web app in light and dark (headless Chrome).
Usage: python scripts/shoot.py [scene ...]"""
import json, subprocess, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = (ROOT / "web" / "index.html").as_uri()
OUT = ROOT / "screenshots"
OUT.mkdir(exist_ok=True)

SAMPLE_BETS = [
    {"id": "b1", "gameId": "x", "sport": "NFL", "matchup": "PIT @ BAL", "start": "2026-11-23", "team": "PIT", "isHome": False,
     "price": 145, "stakeCents": 2500, "p": 0.43, "placedAt": "2026-11-22T15:00:00Z", "closing": 130, "result": "won"},
    {"id": "b2", "gameId": "y", "sport": "NFL", "matchup": "DAL @ PHI", "start": "2026-11-27", "team": "DAL", "isHome": False,
     "price": 160, "stakeCents": 2000, "p": 0.4, "placedAt": "2026-11-26T15:00:00Z", "closing": 170, "result": "lost"},
    {"id": "b3", "gameId": "z", "sport": "NFL", "matchup": "LAC @ TB", "start": "2026-12-06", "team": "LAC", "isHome": False,
     "price": 120, "stakeCents": 1800, "p": 0.47, "placedAt": "2026-12-02T15:00:00Z", "closing": None, "result": "open"},
]

SAMPLE_MARKETS = subprocess.run([sys.executable, str(ROOT / "scripts" / "sample_markets.py")],
                                capture_output=True, text=True, check=True).stdout


SAMPLE_PROPS = Path("/tmp/props.json").read_text() if Path("/tmp/props.json").exists() else "null"


def scenes(page):
    yield "slate", lambda: None
    yield "slate-scrolled", lambda: page.mouse.wheel(0, 700)
    def game():
        page.click("[data-game]")
        time.sleep(0.6)
    yield "game", game
    def game_keys():
        page.click("[data-game]"); time.sleep(0.5)
        for k in ["1", "3", "5"]:
            page.click(f'[data-key="{k}"]')
        page.evaluate("document.querySelector('#sheet').scrollTop = 9999"); time.sleep(0.3)
    yield "game-keypad", game_keys
    def game_kalshi():
        page.click("[data-game]"); time.sleep(0.6)
        page.evaluate("document.querySelector('#sheet').scrollTop = 420"); time.sleep(0.3)
    yield "game-kalshi", game_kalshi
    def markets():
        page.click('[data-view="markets"]'); time.sleep(0.3)
    yield "markets", markets
    def markets2():
        page.click('[data-view="markets"]'); time.sleep(0.2); page.mouse.wheel(0, 1100); time.sleep(0.3)
    yield "markets-scrolled", markets2
    def contract():
        page.click('[data-view="markets"]'); time.sleep(0.3)
        page.click("[data-contract] >> nth=9"); time.sleep(0.6)
    yield "contract", contract
    def contract2():
        page.click('[data-view="markets"]'); time.sleep(0.3)
        page.click("[data-contract] >> nth=9"); time.sleep(0.6)
        page.evaluate("document.querySelector('#sheet').scrollTop = 9999"); time.sleep(0.3)
    yield "contract-keypad", contract2
    def props():
        page.click('[data-view="props"]'); time.sleep(0.3)
    yield "props", props
    def props2():
        page.click('[data-view="props"]'); time.sleep(0.2); page.mouse.wheel(0, 900); time.sleep(0.3)
    yield "props-scrolled", props2
    def prop():
        page.click('[data-view="props"]'); time.sleep(0.3)
        page.click("[data-prop] >> nth=5"); time.sleep(0.6)
    yield "prop", prop
    def prop2():
        page.click('[data-view="props"]'); time.sleep(0.3)
        page.click("[data-prop] >> nth=5"); time.sleep(0.6)
        page.evaluate("document.querySelector('#sheet').scrollTop = 9999"); time.sleep(0.3)
    yield "prop-keypad", prop2
    def bets():
        page.click('[data-view="bets"]'); time.sleep(0.3)
    yield "bets", bets
    def model():
        page.click('[data-view="model"]'); time.sleep(0.3)
    yield "model", model
    def model2():
        page.click('[data-view="model"]'); time.sleep(0.2); page.mouse.wheel(0, 900); time.sleep(0.3)
    yield "model-charts", model2
    def ratings():
        page.click('[data-view="ratings"]'); time.sleep(0.3)
    yield "ratings", ratings
    def intro():
        page.click("#open-help"); time.sleep(0.6)
    yield "intro", intro
    def intro2():
        page.click("#open-help"); time.sleep(0.6)
        page.evaluate("document.querySelector('#sheet').scrollTop = 9999"); time.sleep(0.3)
    yield "intro-end", intro2
    def settings():
        page.click("#open-settings"); time.sleep(0.6)
    yield "settings", settings

def main(only):
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        for scheme in ("light", "dark"):
            ctx = browser.new_context(viewport={"width": 393, "height": 852}, device_scale_factor=2,
                                      color_scheme=scheme, is_mobile=True, has_touch=True)
            ctx.add_init_script(f"localStorage.setItem('closer.bets', JSON.stringify({json.dumps(SAMPLE_BETS)})); localStorage.setItem('closer.seenIntro', 'true')")
            if "--no-markets" not in sys.argv:
                ctx.add_init_script("window.CLOSER_MARKETS = " + SAMPLE_MARKETS + ";")
            if "--no-props" not in sys.argv:
                ctx.add_init_script("window.CLOSER_PROPS = " + SAMPLE_PROPS + ";")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: m.type == "error" and errors.append(m.text))
            for name, act in scenes(page):
                if only and name not in only:
                    continue
                page.goto(URL); page.wait_for_selector("#view-slate .head"); time.sleep(0.2)
                act(); time.sleep(0.4)
                page.screenshot(path=str(OUT / f"{name}-{scheme}.png"))
            ctx.close()
        browser.close()
    print("errors:", errors or "none")
    print("wrote", sorted(x.name for x in OUT.glob("*.png")))

if __name__ == "__main__":
    main(set(a for a in sys.argv[1:] if not a.startswith("--")))
