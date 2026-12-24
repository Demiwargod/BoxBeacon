"""
QR codes, drawn as pictures that can go straight into a page.

What it does:
    Turns an address or a few words into a square a phone's camera can read.
    It's drawn as SVG, which stays sharp at any size, on screen or on paper.
    Codes are always black on white, because some cameras can't read colours.

What uses it: app/api_alerts.py, to set up a phone.
What it needs: segno, a small library that makes QR codes.
"""

import segno


def qr_code(text: str, about: str, size: int = 4) -> str:
    """A QR code as SVG. `about` says what it's for, for anyone who can't see it. `size` is how wide each dot is."""
    return segno.make(text, error="m", micro=False).svg_inline(scale=size, border=3, dark="#000", light="#fff", title=about, omitsize=True)
