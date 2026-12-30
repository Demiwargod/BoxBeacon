"""
Tests for the dashboard's own files: app/static.

They're read as plain text, no server or browser needed. Each test guards
against something easy to break and hard to notice: a picture that was never
drawn, two files that disagree on a colour, words too pale to read, a form
that does nothing when sent, or a page asking the server for something that
isn't there.
"""

import re
from pathlib import Path

import pytest

from app.device_types import AREAS, TYPES

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
SCRIPTS = ("pictures.js", "front.js", "web.js", "plan.js", "app.js", "events.js", "connected.js", "pages.js", "reports.js", "new-devices.js", "building.js", "shape.js", "smart.js", "network.js", "patches.js", "assist.js", "too-old.js", "office.js", "labels.js", "report.js", "internet.js", "settings.js", "alerts.js", "programs.js", "assistants.js", "changes.js", "signin.js", "cloud.js")


def read(name: str) -> str:
    """One of the dashboard's files."""
    return (STATIC / name).read_text(encoding="utf-8")


def brightness(colour: str) -> float:
    """How bright a colour like #a82722 looks, from 0 to 1, the way the accessibility rules measure it."""
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    """How well one colour shows on another: 1 is invisible, 21 is black on white. Text needs 4.5."""
    light, dark = sorted((brightness(one), brightness(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_every_picture_that_is_asked_for_is_drawn():
    script, pictures = read("app.js"), read("pictures.js")
    wanted = {icon for _, _, icon in TYPES.values()} | {icon for _, icon in AREAS.values()}
    for name in SCRIPTS:
        wanted |= set(re.findall(r'picture\("([a-z]+)"', read(name)))
    wanted |= set(re.findall(r'(?:entry|group)\("[a-z]+", "[^"]+", "([a-z]+)"', script))
    assert len(wanted) > 20
    for icon in wanted:
        assert f"  {icon}: '" in pictures, f"pictures.js has no picture called '{icon}'"


def test_the_circle_the_pages_and_the_wall_agree_on_the_status_colours():
    colours = dict(re.findall(r'(\w+): "(#[0-9a-f]{6})"', re.search(r"const COLOUR = \{.*?\};", read("circle.js"), re.S)[0]))
    page = dict(re.findall(r"--(\w+): (#[0-9a-f]{6});", read("front.css")))
    for stage in ("ok", "warn", "crit", "purple", "unknown", "offline"):
        assert colours[stage] == page[stage], stage
    assert colours["down"] == page["crit"]


def test_status_labels_are_easy_to_read():
    css, checked = read("front.css"), 0
    for names, back, ink in re.findall(r"((?:\.pill\.\w+(?:, )?)+) \{ background: (#[0-9a-f]{6}); color: (#[0-9a-f]{6});", css):
        assert contrast(back, ink) >= 4.5, names
        checked += 1
    assert checked >= 5
    ink = dict(re.findall(r"--(\w+): (#[0-9a-f]{6});", css))
    assert contrast(ink["muted"], ink["page"]) >= 4.5 and contrast(ink["link"], ink["card"]) >= 4.5


def test_the_menus_words_show_up_on_its_purple_and_the_logo_stays_blue():
    menu = dict(re.findall(r"--menu-(\w+): (#[0-9a-f]{6});", read("front.css")))
    for name in ("style.css", "wall.css"):  # the wall screen's bar matches the menu
        assert "var(--menu-dark), var(--menu-light))" in read(name), name
    # The lightest corner is where pale words are hardest to read.
    assert brightness(menu["dark"]) < brightness(menu["light"]) and contrast(menu["light"], menu["text"]) >= 7
    assert read("logo.svg").count('<rect width="64" height="64" rx="14" fill="#0E1A2B"/>') == 1


def test_the_typeface_comes_with_box_beacon_and_with_its_licence():
    fonts = STATIC / "fonts"
    asked_for = set(re.findall(r'url\("fonts/([^"]+)"\)', read("style.css")))
    assert asked_for == {f.name for f in fonts.glob("*.woff2")} and len(asked_for) == 4
    assert asked_for == set(re.findall(r'rel="preload" href="/static/fonts/([^"]+)"', read("index.html")))
    for name in asked_for:
        assert (fonts / name).read_bytes()[:4] == b"wOF2", name  # how every file of this kind starts
    licence = (fonts / "OFL.txt").read_text(encoding="utf-8")
    assert "Chakra Petch" in licence and "SIL OPEN FONT LICENSE Version 1.1" in licence


def test_every_entry_in_the_menu_opens_a_page():
    pages = set(re.findall(r"^PAGES\.(\w+) = ", "\n".join(read(name) for name in SCRIPTS), re.M))
    inside = dict(re.findall(r'"([a-z]+/[a-z]*)": "(\w+)"', re.search(r"const INSIDE = \{.*?\};", read("app.js"), re.S)[0]))
    assert set(inside.values()) <= pages, "an address that leads to a page that isn't there"
    pages |= set(AREAS) | {address[:-1] for address in inside if address.endswith("/")}
    linked = {link.split("/")[0] for name in SCRIPTS for link in re.findall(r'href="#([a-z]+(?:/[a-z]+)?)"', read(name))}
    linked |= set(re.findall(r'(?:entry|group)\("([a-z]+)"', read("app.js")))
    assert {"overview", "issues", "maintenance", "new", "certificates", "cloud", "settings"} <= linked
    assert linked <= pages, linked - pages


def test_the_menu_folds_every_area_the_same_way():
    script, css = read("app.js"), read("style.css")
    assert "menuAreas().map((a) => group(" in script and 'group("cloud"' in script  # areas and Cloud are made by the same few lines
    assert 'class="tabs"' not in script  # an area's types are in the menu, and only there
    # Folded away has to mean out of reach too, or the keyboard would stop at things nobody can see.
    folded = re.search(r"^\.under \{(.*?)\}", css, re.M)[1]
    assert "visibility: hidden" in folded and "0fr" in folded and "transition" in folded
    assert re.search(r"prefers-reduced-motion: reduce\) \{.*\.under \{ transition: none", css)


def test_every_form_does_something_when_it_is_sent():
    everything = "\n".join(read(name) for name in SCRIPTS)
    used = set(re.findall(r'data-form="([A-Za-z-]+)"', everything)) | {"twoStepOff", "twoStepStart"}  # one form has either name
    ready = set(re.findall(r"^FORMS\.(\w+) = ", everything, re.M)) | set(re.findall(r'^FORMS\["([a-z-]+)"\] = ', everything, re.M))
    ready |= set(re.findall(r"^  async (\w+)\(form\)", read("signin.js"), re.M))
    assert len(used) > 8 and used <= ready, used - ready


def test_the_pages_only_ask_for_things_the_server_has():
    from tests.test_users import every_route

    routes = [re.sub(r"\{[^}]+\}", "X", path) for _, path in every_route()] + ["/api/settings/backup"]
    for name in SCRIPTS:
        for path in re.findall(r"[\"'`](/api/[^\"'`?\s]*)", read(name)):
            tidy = re.sub(r"\$\{.*?\}.*", "X", path).rstrip("/")
            assert any(route.startswith(tidy) or tidy.startswith(route) for route in routes), f"{name} asks for {path}"


def test_nothing_comes_from_the_internet():
    # Box Beacon has to work on a network with no way out, and shouldn't tell anyone else who's looking at it.
    page = read("index.html")
    for name in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
        assert (STATIC / name.removeprefix("/static/")).exists(), name
    assert not re.search(r'(?:src|href)="https?://', page) and "@import" not in read("style.css")
    assert not re.search(r"url\(\"?https?://", read("style.css") + read("front.css") + read("network.css") + read("wall.css"))


def test_every_script_is_on_the_page_and_in_these_tests():
    """A script that isn't in the list above wouldn't be checked by anything here."""
    page = re.findall(r'<script src="/static/([^"]+)"', read("index.html"))
    assert page == ["circle.js", *SCRIPTS]


@pytest.mark.parametrize("page", ["index.html", "wall.html"])
def test_no_two_scripts_give_something_the_same_name(page):
    """The scripts share one page. If two of them use a name, the browser refuses the whole of the second, and its pages never open."""
    where, scripts = {}, re.findall(r'<script src="(?:/static/)?([^"]+)"', read(page))
    assert len(scripts) >= 5
    for script in scripts:
        for name in re.findall(r"^(?:async )?(?:const|let|class|function\*?) (\w+)", read(script), re.M):
            where.setdefault(name, []).append(script)
    assert not {name: scripts for name, scripts in where.items() if len(scripts) > 1}


def test_the_overview_and_the_wall_screen_share_their_parts():
    """They're laid out differently, but a bubble, a status label or a 24-hour bar is the same thing on both, so neither may draw one for itself."""
    for name in ("app.js", "wall.js"):
        assert "drawCircle(" in read(name) and "pill(" in read(name), name
        assert 'class="tile' not in read(name) and 'class="over' not in read(name), name
    assert "<rect" not in read("wall.js") and "<circle" not in read("wall.js")
    assert "frontPage(" in read("app.js") and "lastDay(" in read("wall.js")
    for page, sheet in (("index.html", "front.css"), ("wall.html", "front.css")):
        assert sheet in read(page), page
    for sheet in ("style.css", "wall.css"):
        assert not re.search(r"^\.(tile|pill|dot|areas) \{", read(sheet), re.M), sheet


def test_the_coloured_square_in_every_box_can_be_seen():
    """A square without its class has no size."""
    for name in SCRIPTS:
        assert not re.search(r'<span class="k"><i (?!class="sq)', read(name)), name


def dressed(name: str) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """What one style sheet sets for each class name: when it stands on its own, and when it's a part of something else."""
    rules = re.sub(r"/\*.*?\*/", "", read(name), flags=re.S).split("@media print")[0]
    alone, inside = {}, {}
    for names, body in re.findall(r"([^{}]+)\{([^{}]*)\}", rules):
        settings = {line.split(":")[0].strip() for line in body.split(";") if ":" in line}
        for one in (part.strip() for part in names.split(",")):
            if match := re.fullmatch(r"\.([a-z][\w-]*)", one):
                alone.setdefault(match[1], set()).update(settings)
            elif match := re.search(r"\s>?\s*\.([a-z][\w-]*)$", one):
                inside.setdefault(match[1], set()).update(settings)
    return alone, inside


@pytest.mark.parametrize("newer", ["network.css", "reports.css"])
def test_a_new_page_never_changes_how_an_older_one_looks(newer):
    """A name dressed everywhere by one style sheet may also be a small part of a box in another, and that box changes too."""
    alone, _ = dressed(newer)
    for older in ("front.css", "style.css", "network.css"):
        its_own, inside = dressed(older)
        changed = {name: sorted(alone[name] - inside[name]) for name in alone.keys() & inside.keys() - its_own.keys() if alone[name] - inside[name]}
        assert older == newer or not changed, f"{newer} changes how {older} looks: {changed}"


def test_the_wall_screen_never_writes_a_style():
    """Its safety rules refuse styles written into the page, so they would be missing there."""
    page = read("wall.html")
    for name in ("wall.html", *re.findall(r'<script src="([^"]+)"', page)):
        assert "style=" not in read(name), name
    assert "<style" not in page and not re.search(r"<script(?! src=)", page)


def test_the_wall_screen_is_easy_on_a_small_computer():
    """It's on all day, often on a Raspberry Pi. While an animation runs, a browser draws everything 60 times a second, so only the line along the bottom
    may move by itself: what's down is dimmed twice a second by wall.js, and the rings open in steps."""
    css = re.sub(r"/\*.*?\*/", "", read("wall.css"), flags=re.S)
    moving = re.findall(r"([^{};]+)\{[^{}]*animation: ([^;}]+)", css)
    assert {name.strip(): how for name, how in moving if how != "none" and "steps(" not in how} == {".w-run.rolls": "w-roll 60s linear 2s infinite"}
    assert re.search(r"\.flash, \.pill\.flash \{ animation: none; \}", css) and 'classList.toggle("blink"' in read("wall.js")


def test_the_wall_screens_colours_can_be_read_across_a_room():
    css = read("wall.css") + read("front.css")
    named = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", css))
    for ink, back in ((named["menu-dark"], named["gold"]), ("#ffffff", "#1d6439"), ("#b9c6d8", named["navy"]), ("#ffffff", "#1b2a40"), (named["muted"], named["card"]), (named["menu-text"], named["menu-light"])):
        assert contrast(ink, back) >= 4.5, (ink, back)
    assert "background: var(--gold); color: var(--menu-dark)" in css and "background: #1d6439; color: #fff" in css and "color: #b9c6d8" in css


def test_every_picture_the_wall_screen_asks_for_is_there():
    from app.wall_web import _picture

    pictures = set(re.findall(r"^  (\w+): '", read("pictures.js"), re.M))
    asked = {_picture("x", kind, one) for one in (*TYPES, "cloud", "container", "", "nonsense") for kind in ("gateway", "switch", "wifi", "device", "outside", "container", "")} | {_picture("internet", "", "")}
    assert asked <= pictures, asked - pictures


def test_every_page_says_who_makes_it():
    assert "Produced by Demi War Gods Software" in read("index.html")


def test_the_menus_spacer_cannot_hide_the_bubbles():
    # The coloured part of every bubble has the class "fill" too, so a rule for the menu's must say it means the menu's.
    assert 'class="fill"' in read("circle.js") or "fill" in read("circle.js")
    assert not re.search(r"(^|[},\s])\.fill\s*\{", read("style.css").replace("#menu .fill", ""))


def test_every_type_has_a_word_for_just_one_of_it():
    """The lists say "Smart switch" beside each one, so a plural that needs more than its s taking off has to be written out."""
    script = read("front.js")
    written_out = dict(re.findall(r'"?([A-Z][\w ]+)"?: "([^"]+)"', re.search(r"const ONE_OF = \{(.*?)\}", script)[1]))
    for label, _, _ in TYPES.values():
        one = written_out.get(label) or re.sub(r"s$", "", label)
        assert not re.search(r"(che|xe|sse|ie)$", one) and " and " not in one, f"{label} would be shown as {one}"


def test_dates_are_written_in_a_way_windows_knows_too():
    """"%-d" for a day without its nought works on Linux and a Mac. On Windows it's an error, and the whole page fails."""
    code = [file for folder in ("app", "updater", "installer") for file in (STATIC.parent.parent / folder).rglob("*.py")]
    assert len(code) > 50
    assert [file.name for file in code if re.search(r"strftime\([^)]*%-[a-zA-Z]", file.read_text(encoding="utf-8"))] == []


def test_a_floor_is_drawn_without_styles_of_its_own():
    """The wall screen's safety rules throw them away, and everything would be in a heap in the corner."""
    drawing = read("plan.js")
    assert 'style="' not in drawing and "data-at=" in drawing and 'querySelectorAll("[data-at]")' in drawing
