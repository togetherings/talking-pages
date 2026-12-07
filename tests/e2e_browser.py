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


READY = "document.querySelectorAll('#text .w').length > 100 && !document.getElementById('play').disabled"


def check_reading(page, base):
    """Reading along: the words light up in order, Repeat sentence goes back, the keys work, and the
    panels hold the keyboard."""
    frame = testing.open_game(page, base)
    frame.wait_for_function(READY)
    words = frame.evaluate("document.querySelectorAll('#text .w').length")
    assert words > 500, "only %d words are narrated" % words
    # Every narrated word is a word on the page, in reading order, with its own time.
    ordered = frame.evaluate("""() => { var w = document.querySelectorAll('#text .w'), ok = true;
        for (var i = 0; i < w.length; i++) if (+w[i].getAttribute('data-i') !== i) ok = false; return ok; }""")
    assert ordered, "the words are out of order"
    frame.click("#play")
    frame.wait_for_function("document.querySelector('#text .w.on') && document.getElementById('elapsed').textContent === '0:03'",
                            timeout=15000)
    lit = frame.evaluate("+document.querySelector('#text .w.on').getAttribute('data-i')")
    assert lit > 3, "the highlight isn't following the reading (word %d after 3 seconds)" % lit
    assert frame.evaluate("document.querySelectorAll('#text .w.s').length") > 0, "no sentence is highlighted"
    frame.press("body", " ")
    frame.wait_for_function("document.getElementById('audio').paused")
    frame.press("body", "ArrowRight")
    frame.wait_for_function("document.getElementById('elapsed').textContent.indexOf('0:1') === 0")
    frame.click("#repeat")
    frame.wait_for_function("!document.getElementById('audio').paused")
    frame.click("#play")
    # Speed: down to 0.5× and no further.
    for _ in range(20):
        if frame.is_disabled("#slower"):
            break
        frame.click("#slower")
    assert frame.inner_text("#speedValue") == "0.5×", frame.inner_text("#speedValue")
    assert frame.is_disabled("#slower")
    testing.check_panel(page, lambda: frame.click("#wordsBtn"), "#wordsPanel", where=frame, opener="#wordsBtn")
    testing.check_keys_list(page, where=frame)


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
            check_reading(page, base)
            browser.close()
    finally:
        server.shutdown()
    if errors:
        sys.exit("Problems in the browser:\n  " + "\n  ".join(errors))
    print("%s: the browser test passed." % GAME.title)


if __name__ == "__main__":
    main()
