#!/usr/bin/env python3
"""Mechanical verification for the WPFleet wireframe prototype.

Stdlib only. No dependencies, no network, no build step -- the same
constraints the prototype itself is under.

Every task in Sprint 3 ends by running this and requiring exit code 0.

    python docs/wireframes/check_wireframes.py
    python docs/wireframes/check_wireframes.py --strict-nav   # T15 sign-off

What it enforces
----------------
1.  Every .html file parses without raising.
2.  Nothing points off disk -- no http://, https:// or protocol-relative //
    in any src= or href=. This is what keeps the prototype openable from
    file:// with no network.
3.  Every <link href> and <script src> resolves to a file that exists.
4.  Every <a href> ending in .html resolves to a file that exists, so a dead
    nav link cannot survive to the sign-off walk.
5.  Every file in screens/ carries data-screen on <body>.
6.  Every file in screens/ contains the literal string WIREFRAME PROTOTYPE.
7.  Every file in screens/ links tokens.css, components.css and shell.css
    (and components.js + shell.js, without which nothing renders at all).
8.  No literal colour value outside assets/tokens.css. tokens.css is the
    single source of truth for the locked palette; a hex in a screen means
    the design has quietly forked.

--strict-nav additionally requires every route in shell.js's WF.NAV to have
its screen file present. That is false until T14 lands, so it is opt-in and
reported as INFO by default.
"""

from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCREENS = ROOT / "screens"
ASSETS = ROOT / "assets"

REQUIRED_SCREEN_CSS = ("tokens.css", "components.css", "shell.css")
REQUIRED_SCREEN_JS = ("components.js", "shell.js")
BANNER_TEXT = "WIREFRAME PROTOTYPE"

# A literal colour: #rgb, #rgba, #rrggbb or #rrggbbaa, not followed by another
# identifier character.
HEX_COLOUR = re.compile(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})(?![0-9A-Za-z_-])")

# Only look for colours in CSS *value* position -- after a colon, up to the
# end of that declaration. Without this, an element id made of hex letters
# (#decade, #added) reads as a colour and a selector like `#fed-status {}`
# gets reported as a palette fork it plainly is not. The character class
# stops the scan at a quote or a tag boundary so an href="#anchor" sitting
# on the same line as a style="prop:value" cannot be swept in.
CSS_VALUE = re.compile(r":[^;{}\"'\n<>]*")

# Colour functions are equally off-limits outside tokens.css.
COLOUR_FUNC = re.compile(r"\b(?:rgba?|hsla?)\s*\(", re.IGNORECASE)

# Screens build most of their markup as JavaScript strings, so an href to a
# sibling screen never reaches the HTML parser. These find the static ones
# anyway: href="sites.html" inside a JS string, and window.location.href
# assignments. A concatenated expression cannot match, because the captured
# text has to end in .html with no quote in between.
JS_LINKS = (
    re.compile(r"""href=\\?['"]([^'"\\]+\.html)"""),
    re.compile(r"""location\.href\s*=\s*\\?['"]([^'"\\]+\.html)"""),
)


def literal_colours(text: str) -> list[str]:
    """Every literal colour sitting in a CSS value in `text`, deduplicated."""
    found: set[str] = set()
    for value in CSS_VALUE.findall(strip_comments(text)):
        found.update(HEX_COLOUR.findall(value))
    return sorted(found)


class Doc(HTMLParser):
    """Collects the attributes the checks care about."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []        # <link href>
        self.scripts: list[str] = []      # <script src>
        self.anchors: list[str] = []      # <a href>
        self.other_urls: list[tuple[str, str]] = []  # (tag, url) for img/iframe/etc
        self.body_attrs: dict[str, str] = {}
        self.saw_body = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "link" and "href" in a:
            self.links.append(a["href"])
        elif tag == "script" and "src" in a:
            self.scripts.append(a["src"])
        elif tag == "a" and "href" in a:
            self.anchors.append(a["href"])
        elif tag == "body":
            self.saw_body = True
            self.body_attrs = a
        elif "src" in a:
            self.other_urls.append((tag, a["src"]))


class Report:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0

    def check(self, ok: bool, label: str, detail: str = "") -> bool:
        if ok:
            self.passed += 1
            print(f"PASS  {label}")
        else:
            self.failed += 1
            print(f"FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        return ok

    def info(self, label: str) -> None:
        print(f"INFO  {label}")


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def is_external(url: str) -> bool:
    u = url.strip()
    return u.startswith(("http://", "https://", "//")) or u.startswith("data:")


def resolves(source: Path, url: str) -> bool:
    """Does a relative URL point at a file that exists on disk?"""
    target = url.split("#", 1)[0].split("?", 1)[0].strip()
    if not target:
        return True  # pure in-page anchor
    return (source.parent / target).resolve().exists()


def strip_comments(css_or_html: str) -> str:
    """Drop /* ... */ and <!-- ... --> so commentary never trips the colour check."""
    text = re.sub(r"/\*.*?\*/", "", css_or_html, flags=re.S)
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict-nav",
        action="store_true",
        help="also require every WF.NAV route to have its screen file present (T15)",
    )
    args = parser.parse_args()

    report = Report()

    html_files = sorted(p for p in ROOT.rglob("*.html"))
    screen_files = sorted(p for p in SCREENS.rglob("*.html")) if SCREENS.is_dir() else []

    if not html_files:
        print("FAIL  no .html files found under docs/wireframes/")
        return 1

    # ---- per-file checks -------------------------------------------------
    for path in html_files:
        name = rel(path)
        text = path.read_text(encoding="utf-8")

        doc = Doc()
        try:
            doc.feed(text)
            doc.close()
            report.check(True, f"{name}: parses")
        except Exception as exc:  # noqa: BLE001 - any parse error is a failure
            report.check(False, f"{name}: parses", f"{type(exc).__name__}: {exc}")
            continue

        # 2. self-contained: nothing off disk
        external = [u for u in doc.links + doc.scripts if is_external(u)]
        external += [u for _, u in doc.other_urls if is_external(u)]
        external += [u for u in doc.anchors if is_external(u)]
        report.check(
            not external,
            f"{name}: no external URLs",
            "off-disk references: " + ", ".join(external),
        )

        # 3. assets resolve
        missing_assets = [
            u for u in doc.links + doc.scripts
            if not is_external(u) and not resolves(path, u)
        ]
        report.check(
            not missing_assets,
            f"{name}: linked assets exist",
            "missing: " + ", ".join(missing_assets),
        )

        # 4. no dead .html links
        dead = [
            u for u in doc.anchors
            if not is_external(u)
            and u.split("#", 1)[0].split("?", 1)[0].endswith(".html")
            and not resolves(path, u)
        ]
        report.check(not dead, f"{name}: no dead .html links", "dead: " + ", ".join(dead))

        # 8. no literal colours outside tokens.css (inline <style> blocks)
        hexes = literal_colours(text)
        report.check(
            not hexes,
            f"{name}: no literal colour values",
            "found: " + ", ".join(hexes) + " -- use a token from assets/tokens.css",
        )

        # 5/6/7. conventions that apply only inside screens/
        if SCREENS.is_dir() and SCREENS in path.parents:
            report.check(
                "data-screen" in doc.body_attrs and bool(doc.body_attrs["data-screen"]),
                f"{name}: <body data-screen>",
                "screens must declare a screen key on <body>",
            )
            report.check(
                BANNER_TEXT in text,
                f"{name}: carries the '{BANNER_TEXT}' banner",
                "a reviewer must never mistake a mockup for the running app",
            )
            css_missing = [
                c for c in REQUIRED_SCREEN_CSS
                if not any(link.endswith(c) for link in doc.links)
            ]
            report.check(
                not css_missing,
                f"{name}: links the shared stylesheets",
                "not linked: " + ", ".join(css_missing),
            )
            js_missing = [
                j for j in REQUIRED_SCREEN_JS
                if not any(src.endswith(j) for src in doc.scripts)
            ]
            report.check(
                not js_missing,
                f"{name}: links the shared scripts",
                "not linked: " + ", ".join(js_missing),
            )

    # ---- asset-level checks ---------------------------------------------
    for css in sorted(ASSETS.glob("*.css")) if ASSETS.is_dir() else []:
        if css.name == "tokens.css":
            continue
        source = css.read_text(encoding="utf-8")
        offenders = literal_colours(source) + sorted(set(COLOUR_FUNC.findall(strip_comments(source))))
        report.check(
            not offenders,
            f"{rel(css)}: no literal colour values",
            "found: " + ", ".join(offenders) + " -- every colour must come from tokens.css",
        )

    if (ASSETS / "tokens.css").is_file():
        tokens_src = (ASSETS / "tokens.css").read_text(encoding="utf-8")
        defined = set(re.findall(r"^\s*(--[a-z0-9-]+)\s*:", tokens_src, re.M))
        report.check(
            len(defined) >= 60,
            f"assets/tokens.css: >=60 tokens (found {len(defined)})",
        )
        unresolved = sorted(set(re.findall(r"var\((--[a-z0-9-]+)\)", tokens_src)) - defined)
        report.check(
            not unresolved,
            "assets/tokens.css: every var() reference resolves",
            "undefined: " + ", ".join(unresolved),
        )

        # Any token used anywhere in the prototype must actually be defined,
        # or it silently renders as nothing.
        used: set[str] = set()
        for src in list(ROOT.rglob("*.css")) + list(ROOT.rglob("*.html")) + list(ROOT.rglob("*.js")):
            used |= set(re.findall(r"var\((--[a-z0-9-]+)", src.read_text(encoding="utf-8")))
        undefined = sorted(used - defined)
        report.check(
            not undefined,
            "every var(--token) used in the prototype is defined in tokens.css",
            "undefined: " + ", ".join(undefined),
        )

    # ---- links written as JavaScript strings ----------------------------
    # Opt-in, because mid-sprint a screen legitimately links a screen that a
    # later task has not created yet. T15 turns it into a hard gate.
    js_dead: list[str] = []
    for path in html_files + (sorted(ASSETS.glob("*.js")) if ASSETS.is_dir() else []):
        text = path.read_text(encoding="utf-8")
        for pattern in JS_LINKS:
            for target in pattern.findall(text):
                if not is_external(target) and not resolves(path, target):
                    js_dead.append(f"{rel(path)} -> {target}")
    js_dead = sorted(set(js_dead))
    if args.strict_nav:
        report.check(
            not js_dead,
            "no dead .html links inside JavaScript strings",
            "dead: " + ", ".join(js_dead),
        )
    elif js_dead:
        report.info(
            f"{len(js_dead)} .html link(s) in JS strings do not resolve yet "
            f"(screens not built): {', '.join(js_dead)}"
        )

    # ---- nav route coverage ---------------------------------------------
    shell_js = ASSETS / "shell.js"
    if shell_js.is_file():
        routes = re.findall(r"file:\s*'([^']+\.html)'", shell_js.read_text(encoding="utf-8"))
        present = [r for r in routes if (SCREENS / r).is_file()]
        label = f"WF.NAV routes present in screens/ ({len(present)} of {len(routes)})"
        if args.strict_nav:
            report.check(
                len(present) == len(routes),
                label,
                "not yet built: " + ", ".join(sorted(set(routes) - set(present))),
            )
        else:
            report.info(label + "  [--strict-nav makes this a hard gate]")

    # ---- summary ---------------------------------------------------------
    print()
    print(
        f"{len(screen_files)} screens checked, "
        f"{report.passed} checks passed, {report.failed} failed "
        f"({len(html_files)} html files total)"
    )
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
