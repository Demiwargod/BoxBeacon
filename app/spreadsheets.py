"""
Lists as spreadsheets: a file that opens in Excel, Google Sheets or Numbers.

What it does:
    Turns rows into a CSV file, which every spreadsheet program can open. Two
    things need care:

      * Excel only gets accents right if the file starts with a certain mark.
      * A cell that starts with = + - or @ is run as a formula. Devices choose
        their own names, so one called =HYPERLINK(...) could do harm. Those get
        an apostrophe in front, which makes a spreadsheet show them as text.

What uses it: app/api_reports.py.
What it needs: nothing. csv comes with Python.
"""

from __future__ import annotations

import csv
import io
import time

FORMULA = ("=", "+", "-", "@", "\t", "\r")


def cell(value):
    """A value as it should go in a cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return value
    text = str(value).replace("\n", " ")
    return "'" + text if text.startswith(FORMULA) else text


def when(ts: float | None) -> str:
    """A time that a spreadsheet understands as a date."""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""


def sheet(headings: list[str], rows) -> bytes:
    """A whole file, ready to download."""
    page = io.StringIO()
    writer = csv.writer(page)
    writer.writerow(headings)
    writer.writerows([cell(value) for value in row] for row in rows)
    return page.getvalue().encode("utf-8-sig")
