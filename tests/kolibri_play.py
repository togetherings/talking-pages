"""
Play steps for `edugame kolibri-test`: how a learner reads with Talking Pages, so the test can check
that Kolibri keeps their place, their speed and their saved words. (This file is never put in the zip.)

`game` can: click(selector), fill(selector, text), text(selector), press(*keys),
hold(key, ms), js(expression), wait_for(expression), check(condition, what), shot(name).
game.data is kept from the first visit to the second.
"""

READY = "document.querySelectorAll('#text .w').length > 100 && !document.getElementById('play').disabled"


def first_visit(game):
    game.check(game.wait_for(READY), "the book's first chapter is showing, with its words")
    game.check(game.js("!!document.querySelector('#text img')"), "the chapter's picture is showing")
    # Tap a word: it is read aloud, and its meaning comes from the book's glossary.
    game.click("#text .w:text-is('conceited')")
    game.check(game.wait_for("document.getElementById('popDef').textContent.indexOf('proud') >= 0"),
               "the glossary says what 'conceited' means")
    game.wait_for("document.getElementById('audio').paused")
    game.click("#saveWord")
    game.click("#popClose")
    game.click("#faster")
    game.click("#faster")
    # Skip forward 15 seconds twice: the place is saved as the learner goes.
    game.click("#forward")
    game.page.wait_for_timeout(300)
    game.click("#forward")
    game.check(game.wait_for("document.getElementById('audio').paused && document.getElementById('elapsed').textContent >= '0:45'"),
               "30 seconds on from the word: %s" % game.text("#elapsed"))
    game.shot("reading")
    game.data["elapsed"] = game.text("#elapsed")
    game.page.wait_for_timeout(2500)          # Kolibri sends a save about 2 seconds after it's made


def came_back(game):
    # The learner carries on where they were, at their speed, with their word.
    game.check(game.wait_for(READY), "the chapter opened again")
    game.check(game.wait_for("document.getElementById('elapsed').textContent === %r" % game.data["elapsed"]),
               "came back to %s: %s" % (game.data["elapsed"], game.text("#elapsed")))
    game.check(game.text("#speedValue") == "1.2×", "the speed is still 1.2×: %s" % game.text("#speedValue"))
    game.check(game.text("#wordsCount") == "1", "one saved word: %s" % game.text("#wordsCount"))
    game.check(game.js("!!document.querySelector('#text .w.saved')"), "the saved word is marked in the text")
