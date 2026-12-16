"""
Tests for app/static/style.css and the dashboard page - the two rows of tabs.

Every area needs its own colours, or its tab, its row of types and its panel
would show no colour at all. These tests read the stylesheet as plain text
and check that each area listed in app/device_types.py has colours there, so
a new area cannot be added without them.

What it needs: nothing but the files themselves; no server is started.
"""

import re
from pathlib import Path

from app.device_types import AREAS

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def tab_colours() -> dict[str, tuple[str, str]]:
    """Read style.css and return each tab's colour pair, e.g. {"network": ("#071a33", "#12386b")}."""
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    pattern = r'\[data-tab="([a-z]+)"\][^{]*\{\s*--from:\s*(#[0-9a-fA-F]{6});\s*--to:\s*(#[0-9a-fA-F]{6});'
    return {key: (start, end) for key, start, end in re.findall(pattern, css)}


def test_every_area_has_a_tab_colour():
    colours = tab_colours()
    for key in AREAS:
        assert key in colours, f"style.css has no tab colour for '{key}'"


def test_overview_has_a_tab_colour():
    assert "overview" in tab_colours()


def test_every_tab_colour_is_different():
    # Two tabs the same colour would make it hard to tell which one is open.
    starts = [start.lower() for start, _ in tab_colours().values()]
    assert len(starts) == len(set(starts))


def test_page_has_both_rows_of_tabs_and_panel_in_one_cabinet():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    cabinet = page.index('class="cabinet"')
    assert cabinet < page.index('id="tabs"') < page.index('id="subtabs"') < page.index('id="main"')


def test_every_type_picture_is_drawn():
    # The dashboard draws each type's picture; a missing one would show as blank.
    from app.device_types import TYPES

    script = (STATIC / "app.js").read_text(encoding="utf-8")
    for _, _, icon in list(TYPES.values()) + [(None, None, icon) for _, icon in AREAS.values()]:
        assert f"  {icon}: '" in script, f"app.js has no picture called '{icon}'"


def test_issues_badge_is_a_button():
    # It opens the Overview filtered to the worst problems, so it must be pressable by keyboard too.
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<button id="overall"' in page
