"""
Reading what's sent to Box Beacon, without trusting it.

What it does:
    A request can claim to be small and then send without end, or hold things
    that look like numbers and aren't. read_body() stops as soon as there's too
    much, whatever the request said about its size. json_object() turns it into
    a dictionary, and refuses "NaN" and "Infinity": Python accepts those as
    numbers, but a browser can't read a page that has one in it. Half a
    character becomes a question mark, because nothing could keep it.

What uses it: app/main.py and app/agent_listener.py, for everything they receive.
What it needs: FastAPI.
"""

from __future__ import annotations

import json

from fastapi import HTTPException, Request

MOST = 1024 * 1024  # more than any page of Settings needs


async def read_body(request: Request, most: int = MOST) -> bytes:
    """Everything that was sent, refused as soon as it's more than `most` bytes."""
    body = bytearray()
    async for part in request.stream():
        body += part
        if len(body) > most:
            raise HTTPException(413, "That's too much to send at once.")
    return bytes(body)


def _not_a_number(word: str) -> None:
    """Called for NaN, Infinity and -Infinity."""
    raise ValueError(f"{word} isn't a number")


def _whole_letters(body):
    """What was sent, with "?" where there was only half a character.

    An emoji is sent as two halves. One half by itself is allowed in JSON and
    means nothing, and the database can't keep it.
    """
    text = json.dumps(body, ensure_ascii=False)
    try:
        text.encode()
        return body
    except UnicodeEncodeError:
        return json.loads(text.encode(errors="replace"))


async def json_object(request: Request, most: int = MOST) -> dict:
    """The JSON object that was sent, or a clear refusal."""
    try:
        body = _whole_letters(json.loads(await read_body(request, most), parse_constant=_not_a_number))
    except (ValueError, RecursionError) as problem:
        raise HTTPException(400, f"That isn't JSON Box Beacon can read: {problem}") from None
    if not isinstance(body, dict):
        raise HTTPException(400, "expected a JSON object")
    # For the change log: what someone called the thing they added or changed. Nothing else that was typed is kept.
    request.state.named = body["name"] if isinstance(body.get("name"), str) else ""
    return body
