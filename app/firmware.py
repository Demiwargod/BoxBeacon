"""
The newest firmware for switches that can't look for it themselves.

What it does:
    A switch says which version it has, but not whether there's a newer one.
    This is a short list of the newest version of each model Box Beacon knows,
    taken from the makers' own pages, and a way to compare the two. A model
    that isn't here is shown as "Can't tell", never as up to date.

    The list is brought up to date with each release of Box Beacon, and the
    page says when that was.

What uses it: app/patches.py (the Updates page).
What it needs: nothing but Python.
"""

from __future__ import annotations

import re

LISTED_ON = "23 Dec 2026"
_NOTICES = "https://www.zyxel.com/global/en/support/security-advisories/zyxel-security-advisory-for-"
# What was wrong with older versions, the worst first: (the version that put it right, what to say, the maker's own notice).
_GS1900 = [((2, 90, 3), "Attackers have used a hole in this version to take over GS1900 switches, with no password needed (CVE-2026-107441). The new one closes it.",
            _NOTICES + "out-of-bounds-write-vulnerability-in-gs1900-series-switches-11-03-2026"),
           ((2, 90, 4), "The version on it has a hole that could let someone on your network run commands on the switch (CVE-2026-124634). This one closes it.",
            _NOTICES + "buffer-overflow-vulnerability-in-the-zdp-attribute-processing-function-in-gs1900-series-switches-12-15-2026")]
_GS1200 = [((1, 0, 5), "The version on it has six known holes, and one of them needs no password (CVE-2026-109102). This one closes them.",
            _NOTICES + "multiple-vulnerabilities-in-gs1200v3-series-switches-12-01-2026")]
# Zyxel puts the exact model in the middle of the version: 2.80(ABTQ.0) is release 0 of version 2.80, for model ABTQ, the GS1900-48HPv2.
# Those four letters -> (the model, the newest version, what was wrong with older ones).
ZYXEL = {
    **{code: (f"GS1900-{model}", f"2.90({code}.4)", _GS1900) for code, model in {
        "ABTQ": "48HPv2", "AAHH": "8", "AAHI": "8HP", "AAZI": "10HP", "AAHJ": "16", "AAHL": "24", "AAHK": "24E", "ABTO": "24EP", "ABTP": "24HPv2", "AAHN": "48"}.items()},
    **{code: (f"GS1200-{model}", f"1.00({code}.5)", _GS1200) for code, model in {
        "ACPS": "5v3", "ACPT": "8v3", "ACPW": "10v3", "ACPU": "5HPv3", "ACPV": "8HPv3"}.items()},
}


def zyxel_parts(version: str) -> tuple[str, tuple[int, int, int]] | None:
    """The four letters, and the version as numbers to compare: "2.80(ABTQ.0)" -> ("ABTQ", (2, 80, 0))."""
    match = re.match(r"\s*V?(\d+)\.(\d+)\(([A-Z]{4})\.(\d+)\)", version)
    return (match[3], (int(match[1]), int(match[2]), int(match[4]))) if match else None


def newest_for(make: str, version: str) -> dict | None:
    """What's known about newer firmware: {"model", "new", "behind", "why", "notice"}, or None when this model isn't on the list."""
    parts = zyxel_parts(version) if make == "Zyxel" else None
    if not parts or parts[0] not in ZYXEL:
        return None
    model, new, holes = ZYXEL[parts[0]]
    why, notice = next(((words, link) for fixed_in, words, link in holes if parts[1] < fixed_in), ("", ""))
    return {"model": model, "new": new, "behind": parts[1] < zyxel_parts(new)[1], "why": why, "notice": notice}
