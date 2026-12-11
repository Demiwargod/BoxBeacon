# Release checklist (Test 2: clean install)

Test 1 (`pytest`) proves the code. This checklist proves the product: a brand
new user can install it from the README and everything works. Do it on a real
Raspberry Pi before every release, and paste the result into the pull request.

## Before you start

- [ ] Test 1 has passed on this exact version (`pytest`)
- [ ] `CHANGELOG.md` has every change listed under Unreleased
- [ ] Version number decided (MAJOR.MINOR.PATCH) and set in `app/__init__.py`

## Clean install

Use a Pi with no previous Box Beacon install, or remove the old one first:
`docker compose down -v && rm -rf boxbeacon`

- [ ] Follow the README Quick start word for word; note any step that is unclear
- [ ] `docker compose up -d --build` finishes without errors
- [ ] `docker compose ps` shows every container as healthy
- [ ] The dashboard opens at `http://<pi-ip>:8080` and asks for a login
- [ ] The Pi's own agent appears within 1 minute

## Every tab

- [ ] Overview: heat map, totals and recent changes all show
- [ ] Network: UniFi devices listed with correct online status
- [ ] Raspberry Pi: CPU, memory, temperature and disk bars look right
- [ ] QNAP: each NAS shows volumes and disk health
- [ ] Home Assistant: version, log errors and updates match HA itself
- [ ] Windows: a PC with the agent installed reports within 2 minutes
- [ ] Services: ping, port and web checks show the right result
- [ ] Detail pop-up opens from a heat map tile and closes again

## Failure checks

- [ ] Stop one agent: its tile turns red within the stale time
- [ ] Give a collector a wrong password: its tile shows a readable error
- [ ] Restart the container: devices and recent changes are still there

## Look and feel

- [ ] Logo shows in the header and browser tab
- [ ] Phone width (about 390 px): tabs scroll, tiles readable, pop-up fits
- [ ] Light and dark mode both readable
- [ ] Screenshots in `docs/` retaken if anything looks different

## Release

- [ ] Unreleased in `CHANGELOG.md` renamed to the version and date
- [ ] Owner gives the go-ahead; the release is committed, tagged (`git tag v0.2.0`) and pushed
- [ ] GitHub release notes copied from the changelog
- [ ] Help pages and www.boxbeacon.com updated
