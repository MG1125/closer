"""Inline web/ into one self-contained HTML page (dist/closer.html) for hosting where
only a single file is allowed. The multi-file web/ folder stays the real app."""
import base64, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def theme_aware(css: str) -> str:
    """Let a host page force light or dark with data-theme on <html>."""
    m = re.search(r"@media \(prefers-color-scheme: dark\) \{\n  :root \{(.*?)\n  \}\n\}", css, re.S)
    body = m.group(1)
    forced = (f"@media (prefers-color-scheme: dark) {{\n  :root:not([data-theme=\"light\"]) {{{body}\n  }}\n}}\n"
              f":root[data-theme=\"dark\"] {{{body}\n}}\n:root[data-theme=\"light\"] {{ color-scheme: light; }}\n"
              f":root[data-theme=\"dark\"] {{ color-scheme: dark; }}")
    return css.replace(m.group(0), forced)


def main():
    html = (WEB / "index.html").read_text()
    css = theme_aware((WEB / "styles.css").read_text())
    icon = base64.b64encode((WEB / "icons" / "icon-192.png").read_bytes()).decode()
    scripts = "".join(f"<script>\n{(WEB / n).read_text()}\n</script>\n" for n in ("data.js", "markets.js", "props.js", "odds.js", "app.js"))
    html = re.sub(r'\s*<link rel="manifest"[^>]*>', "", html)
    html = re.sub(r'\s*<link rel="apple-touch-icon"[^>]*>', "", html)
    html = re.sub(r'<link rel="icon"[^>]*>', f'<link rel="icon" type="image/png" href="data:image/png;base64,{icon}">', html)
    html = html.replace('<link rel="stylesheet" href="styles.css">', f"<style>\n{css}\n</style>")
    html = re.sub(r'\s*<!-- Data refreshes on GitHub Pages.*?-->\s*<meta name="closer-data"[^>]*>\s*<script id="loader">.*?</script>', "", html, flags=re.S)
    html = html.replace("</body>", "<script>window.CLOSER_EMBEDDED = true;</script>\n" + scripts + "</body>")
    out = ROOT / "dist" / "closer.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html)
    print(out, len(html), "bytes")


if __name__ == "__main__":
    main()
