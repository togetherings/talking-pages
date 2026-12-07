"""
The game's browser test: plays it in Chromium on EduGame Kit's test page, which pretends to be a learning
system (Kolibri). The Build workflow runs it (game.yml's "browser-tests" input):

    python -m tests.e2e_browser [--screenshots DIR]

Needs EduGame Kit and Playwright: pip install playwright && python -m playwright install chromium.
It checks every language opens and fits a phone, plays tests/kolibri_play.py (the steps a real Kolibri
plays later), and fails on any error or warning in the browser. Add the game's own checks in main().
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

from edugame import project, testing

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = project.load(ROOT)


def check_languages(page, base, shots):
    """Each language opens, the page says which it is, and nothing is wider than a phone."""
    for code in GAME.languages:
        frame = testing.open_game(page, base, lang=code)
        assert frame.evaluate("document.documentElement.lang") == code, code
        if shots:
            page.screenshot(path=os.path.join(shots, "%s.png" % code))
        page.set_viewport_size({"width": 390, "height": 800})
        assert testing.fits(frame), "%s: the game is wider than a phone" % code
        page.set_viewport_size({"width": 1100, "height": 900})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", help="a folder for screenshots")
    args = parser.parse_args()
    if args.screenshots:
        os.makedirs(args.screenshots, exist_ok=True)
    server, base = testing.serve(ROOT)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1100, "height": 900})
            errors = testing.watch(context)
            page = context.new_page()
            check_languages(page, base, args.screenshots)
            testing.play_steps(page, base, ROOT, shots=args.screenshots)
            # The game's own checks go here: open it with testing.open_game(page, base), play it, and look at
            # what's on the page, and what was saved: cmi, record = testing.saved(page, GAME.id).
            browser.close()
    finally:
        server.shutdown()
    if errors:
        sys.exit("Problems in the browser:\n  " + "\n  ".join(errors))
    print("%s: the browser test passed." % GAME.title)


if __name__ == "__main__":
    main()
