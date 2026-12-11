# Contributing to Box Beacon

Box Beacon is built to a small set of rules. They apply to every change, from a
typo fix to a new edition, and to people and AI assistants alike.

## The ten rules

1. **Nothing is committed until the owner says so.**
   Changes are prepared in a working copy and handed over for review. Nothing
   is committed, pushed, tagged or published until the owner gives the
   go-ahead for that specific change. `main` is protected: changes arrive
   through pull requests with passing tests.
2. **Test twice before anything is published.**
   - *Test 1 – automated:* `pytest` passes, with new or updated tests for the change.
   - *Test 2 – clean install:* a fresh Docker install on a Raspberry Pi,
     following `docs/RELEASE_CHECKLIST.md`.
   Both results go in the pull request. A release needs both.
3. **Everything goes in the changelog.**
   `CHANGELOG.md` uses [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
   and [Semantic Versioning](https://semver.org/). Every change adds a line
   under *Unreleased* in the same commit.
4. **Python wherever possible.**
   Exceptions, each explained at the top of the file: the Windows agent
   (PowerShell), the dashboard (HTML/CSS/JavaScript), Docker files, and
   one-line shell installers. New exceptions are agreed first.
5. **Every piece of code explains itself.**
   A plain-English header on every file, a docstring on every function,
   comments that explain *why*, and an entry in `docs/learn/README.md`.
6. **We learn as we go.**
   Every change ends with a numbered lesson in `docs/learn/lessons.md`.
7. **Login required, always.**
   No page or API works without signing in, in both editions. Agents use
   revocable tokens. Secrets never go in the repository.
8. **One codebase, two editions.**
   Free and paid editions come from the same code; a licence key enables paid
   features. Free features are never moved behind the paywall.
9. **Every stage ships with training and help.**
   A feature is not done until its user guide page and in-app help exist.
10. **Polished or not shipped.**
    Brand logo and colours everywhere, works on desktop and phone, status shown
    as icon plus word, error messages that say what to do next.

## How a change flows

1. Idea – what should change and why.
2. Build – code, tests, explainer, changelog line, lesson.
3. Test 1 – `pytest`.
4. Review – the owner reads the change and the lesson.
5. Test 2 – clean install on a Pi.
6. Commit – the owner says "commit"; the change is committed and a pull request opened.
7. CI and merge – GitHub Actions runs the tests again.
8. Release – version tag, Docker image, release notes, help, website.

A failure at steps 3, 4 or 5 sends the change back to step 2.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/):
`feat:` new feature · `fix:` bug fix · `docs:` documentation ·
`test:` tests · `refactor:` code tidy with no behaviour change ·
`chore:` housekeeping.

## Running the tests

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## Definition of done

The pull request template carries this checklist; every box is ticked before
merging.

- [ ] Test 1: `pytest` passes, with tests for this change
- [ ] Test 2: clean Pi install passes (`docs/RELEASE_CHECKLIST.md`)
- [ ] File headers, docstrings and `docs/learn/README.md` up to date
- [ ] Lesson added to `docs/learn/lessons.md`
- [ ] Line added under Unreleased in `CHANGELOG.md`
- [ ] User guide and in-app help updated
- [ ] Login enforced on anything new; no secrets in the code
- [ ] Checked on desktop and phone; screenshots retaken if the look changed
- [ ] Marked as free or paid edition
