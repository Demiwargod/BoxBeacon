# Instructions for Claude working on Box Beacon

Read this before doing anything in this repository. These rules come from the
project owner and override your defaults. The full version, with reasons, is in
CONTRIBUTING.md.

## Hard rules

1. **Nothing is committed until the owner says so.** Do not run `git commit`,
   `git push`, `git tag`, `gh release`, `docker push`, or anything that writes
   outside the working copy until the owner explicitly says to commit *this*
   change. Prepare it, hand it over, and wait. When told to commit: commit with
   a Conventional Commits message, push a branch and open a pull request.
   One go-ahead covers one change only; it never carries over.
2. **Test twice.** Run the full test suite (`pytest`) before you hand over a
   change, and say what passed. Remind the owner that Test 2 (the clean Pi
   install in `docs/RELEASE_CHECKLIST.md`) is still needed before release.
   Never say something works if you have not run it.
3. **Update the changelog in the same change.** Add a line under
   `## [Unreleased]` in `CHANGELOG.md`, under Added, Changed, Fixed, Removed or
   Security. Write what a user notices, not how it was coded.
4. **Python wherever possible.** Allowed exceptions: the Windows agent
   (PowerShell), the dashboard (HTML, CSS, JavaScript), Docker files, and
   one-line shell installers. Ask before adding any other language.
5. **Every file explains itself.** Each code file starts with a plain-English
   header (what it does, what uses it, what it needs). Every function has a
   docstring. Comments explain *why*. Keep `docs/learn/README.md` (the code
   guide) up to date when files are added, renamed or change purpose.
6. **Teach as you go.** The owner is learning Python. End every change with a
   short lesson and add it, numbered, to `docs/learn/lessons.md`: the idea used,
   where it is in the code, and a 10-minute try-it-yourself exercise. Introduce
   one new idea at a time and avoid clever code that needs no explaining.
7. **Login is always required.** Never add a page or API route that works
   without authentication (agent reports use their token). Never put secrets in
   the repository.
8. **One codebase, two editions.** Mark every new feature as free or paid.
   Never move a free feature behind the paywall.
9. **Help ships with the feature.** Update the user guide and in-app help in
   the same change.
10. **Polished or not shipped.** Use the brand colours and logo, check desktop
    and phone widths, show status as icon plus word, and write error messages
    that say what to do next.

## How to hand over a change

End every piece of work with these headings, in this order:

- **What changed** – one or two sentences, plus the files touched.
- **Why** – the reason in plain words.
- **Tests** – the command you ran and the result.
- **Changelog** – the line you added.
- **Lesson** – the lesson number and its title.
- **Your next step** – usually: review, run Test 2, then say "commit" and
  Claude commits with the suggested message, for example
  `feat: add email alerts`.

## Project facts

- Server: `app/` (FastAPI, Python 3.12). Agents: `agents/`. Tests: `tests/`.
- Run tests: `pip install -r requirements-dev.txt && pytest`
- Run locally: `UI_USERNAME=admin UI_PASSWORD=change-me-please BOXBEACON_CONFIG=config/config.yaml BOXBEACON_DATA_DIR=./data uvicorn app.main:app --reload --port 8080`
- Brand: navy `#0E1A2B`, gold `#F5B400`, switch grey `#DCE6F2`; status green
  `#0AAC23`, amber `#FBB315`, red `#DC3C3D`. Logo files in `assets/`.
