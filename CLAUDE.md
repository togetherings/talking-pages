# Notes for working on this repository

- My game is a **Saved Game** made with EduGame Kit (github.com/togetherings/edugame-kit). Read the kit's
  docs/MAKING_GAMES.md, docs/HELPER.md (saving) and docs/SCORING.md (scores) before changing saving or scoring.
- The game's files are at the top of the repository; `exclude` in `edugame.json` keeps the README, tests and other
  repository files out of the zip.
- Plain JavaScript that runs on old phones: no build step, no libraries loaded from other servers.
- Games run in sandboxed frames (Kolibri): no forms that submit, `alert()`, pop-ups or downloads, and no
  `focus()` without a tap. Save as the learner plays: a save made as they leave may never arrive.
- 0 is a value: never test a time, index, level or score for truth (`if (!value)`).
- Every word players see is in `lang/*.json`, in every language. Sentence case for everything (titles, buttons,
  labels too), plain words, active voice, and the Oxford comma in English lists.
- Every update: bump `version` in `edugame.json`, add a CHANGELOG section (a plain `## X.Y.Z` heading), and run
  `edugame check .` and `python -m tests.e2e_browser`. GitHub also plays it in a real Kolibri and on the
  Kolibri Games games page.
- Changes reach `main` through pull requests only; the owner merges and publishes releases (tag `vX.Y.Z`).
