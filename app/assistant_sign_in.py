"""
Signing in, for AI assistants: how one asks to be connected, and an admin says yes.

What it does:
    Some assistants have nowhere to put a key. They expect to send the person
    to a sign-in page, as "Sign in with ..." buttons do. This is that, for
    Box Beacon, and it goes like this:

      1. The assistant is refused at /mcp, and told where to read how to sign in
         (the two addresses under /.well-known/).
      2. It introduces itself at /mcp/register, and is given a number to go by.
      3. It sends the person's browser to /assistant/allow. That page is behind
         the usual login, and only an admin can say yes, and for how long.
      4. The browser goes back to the assistant with a code, good for one go and
         five minutes.
      5. The assistant swaps the code for its key at /mcp/token.

    The rules it follows are called OAuth 2.1. Two of them do most of the work:

      * The code only ever goes to an address the assistant gave in step 2. The
        page in step 3 shows whose that is, because the name an assistant gives
        itself could be anyone's.
      * At step 3 the assistant sends the fingerprint of a secret, and at step 5
        the secret. So a code that somebody else gets hold of is no use to them.

    Steps 1, 2 and 5 have no login, because an assistant isn't a person. They
    give nothing away, and nothing is kept until an admin has said yes: the
    number in step 2 is the assistant's own details, signed, so there's no list
    for strangers to fill up.

    It's only offered over https. On plain http, anyone on the way could read
    the code and the key.

What uses it: app/main.py adds these to the web server.
What it needs: app/assistants.py, and a folder for its signing secret.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from html import escape
from pathlib import Path
from urllib.parse import parse_qsl, unquote_plus, urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from .assistants import ADDRESS, Assistants
from .files import read_json, write_private
from .incoming import json_object, read_body

ALLOW, REGISTER, TOKEN = "/assistant/allow", f"{ADDRESS}/register", f"{ADDRESS}/token"
ABOUT_ADDRESS, ABOUT_SIGNING_IN = "/.well-known/oauth-protected-resource", "/.well-known/oauth-authorization-server"
NO_LOGIN = frozenset({REGISTER, TOKEN, ABOUT_ADDRESS, ABOUT_ADDRESS + ADDRESS, ABOUT_SIGNING_IN})   # what an assistant uses before it has a key
LOOK = "look"                      # the one thing there is to ask for
CODE_LASTS = 5 * 60
MOST_CODES = 50
MOST_SENT = 16 * 1024
THIS_COMPUTER = ("127.0.0.1", "localhost", "::1")
SECRET_PRINT = re.compile(r"^[A-Za-z0-9_-]{43}$")            # a SHA-256 fingerprint, written the way web addresses like it
SECRET = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
SITE = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})|\[[0-9A-Fa-f:]{2,45}\])(?::\d{1,5})?$")
NAMES = {"hour": "For an hour", "day": "For a day", "week": "For a week", "always": "Until someone stops it"}


class Refusal(Exception):
    """Something that isn't right. `code` is OAuth's own word for it."""

    def __init__(self, code: str, words: str):
        """What to answer with."""
        super().__init__(words)
        self.code = code


def packed(data: bytes) -> str:
    """Bytes as letters that are safe in a web address."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unpacked(text: str) -> bytes:
    """The bytes again. ValueError if they never were any."""
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def print_of(secret: str) -> str:
    """The fingerprint of a secret, as OAuth writes it."""
    return packed(hashlib.sha256(secret.encode()).digest())


def own_address(request: Request) -> str:
    """This Box Beacon's address as the visitor sees it: "https://status.example.com". A tunnel may have changed the name, and then says what it was."""
    site = request.headers.get("x-forwarded-host") or request.url.netloc
    if not SITE.match(site):
        raise HTTPException(400, "That isn't an address Box Beacon can use.")
    return f"https://{site.casefold()}"


def place_of(address) -> str:
    """Whose address it is, for the person deciding: "assistant.example", or "" for this very computer. Refusal if a code may never be sent there.

    A program on the person's own computer can only listen on plain http. That's
    safe there, and nowhere else.
    """
    try:
        parts = urlsplit(address) if isinstance(address, str) and 0 < len(address) <= 400 and address.isascii() and address.isprintable() else None
        site = (parts.hostname or "") if parts else ""
        if site and not (set(address) & set(" \\<>\"")) and "#" not in address and parts.username is None and parts.password is None and (parts.port or 1):
            if parts.scheme == "https" and SITE.match(parts.netloc):
                return "" if site in THIS_COMPUTER else site
            if parts.scheme == "http" and site in THIS_COMPUTER:
                return ""
    except ValueError:  # brackets that don't match, or a port that isn't a number
        pass
    raise Refusal("invalid_redirect_uri", "The address to go back to has to start with https, or be on the person's own computer.")


def same_place(given: str, known: list[str]) -> bool:
    """Whether an address is one of those the assistant gave. On the person's own computer the port may differ: a program takes whichever is free."""
    if given in known:
        return True
    a = urlsplit(given)
    return a.scheme == "http" and any((b.scheme, b.hostname, b.path, b.query) == (a.scheme, a.hostname, a.path, a.query) for b in map(urlsplit, known))


class SignIns:
    """Who an assistant says it is, what it asked for, and the codes that are out."""

    def __init__(self, assistants: Assistants, folder: str | Path):
        """`folder` is Box Beacon's data folder. The signing secret is made the first time, and has to last: assistants keep their number for years."""
        self.assistants = assistants
        path = Path(folder) / "assistants.json"
        kept = str(read_json(path)[0].get("secret") or "")
        if len(kept) < 40:
            kept = secrets.token_urlsafe(32)
            write_private(path, json.dumps({"secret": kept}))
        self.secret = kept.encode()
        self.codes: dict[str, dict] = {}   # fingerprint of a code -> what was agreed
        self.used: dict[str, tuple] = {}   # fingerprint of a code that's been swapped -> (the assistant's id, until when that's remembered)

    # ------------------------------------------------------------------ step 2: who are you?
    def register(self, body: dict) -> dict:
        """Give an assistant a number to go by. It holds the assistant's own details and is signed, so nothing has to be kept."""
        back = body.get("redirect_uris")
        if not isinstance(back, list) or not 1 <= len(back) <= 5:
            raise Refusal("invalid_redirect_uri", "Give 1 to 5 redirect_uris.")
        for address in back:
            place_of(address)
        name = " ".join("".join(c for c in str(body.get("client_name") or "") if c.isprintable() and c not in "<>").split())[:40].strip()
        details = packed(json.dumps([name, back], ensure_ascii=False, separators=(",", ":")).encode())
        return {"client_id": f"bbc_{details}.{self._signed(details)}", "client_id_issued_at": int(time.time()), "client_name": name or "AI assistant", "redirect_uris": back,
                "grant_types": ["authorization_code"], "response_types": ["code"], "token_endpoint_auth_method": "none", "scope": LOOK}

    def _signed(self, details: str) -> str:
        """The signature on some details."""
        return packed(hmac.new(self.secret, details.encode(), hashlib.sha256).digest())

    def _known(self, number) -> tuple[str, list[str]]:
        """The name and the addresses inside a number, if it's one of ours."""
        details, _, signature = str(number or "").removeprefix("bbc_").partition(".")
        if not signature.isascii() or not hmac.compare_digest(signature, self._signed(details)):
            raise Refusal("invalid_client", "Box Beacon doesn't know this assistant. Take it out of your assistant's settings and add it again.")
        name, back = json.loads(unpacked(details))
        return name, back

    # ------------------------------------------------------------------ step 3: may it?
    def asked(self, query: str, address: str) -> dict:
        """What an assistant asks for, from the page's address. Refusal has nowhere safe to go back to; HTTPException never happens here.

        "wrong" is set when the assistant made a mistake it should be told about.
        """
        given = dict(parse_qsl(query[:8000], keep_blank_values=True))
        name, known = self._known(given.get("client_id"))
        back = given.get("redirect_uri") or (known[0] if len(known) == 1 else "")
        if not back or not same_place(back, known):
            raise Refusal("invalid_request", "It asked to be answered at an address that isn't its own.")
        wish = {"number": given["client_id"], "name": name, "back": back, "place": place_of(back), "state": given.get("state"), "print": given.get("code_challenge", ""), "address": address, "wrong": None}
        if given.get("response_type") != "code":
            wish["wrong"] = ("unsupported_response_type", "Only response_type=code is offered.")
        elif given.get("code_challenge_method") != "S256" or not SECRET_PRINT.match(wish["print"]):
            wish["wrong"] = ("invalid_request", "Send a code_challenge, with the method S256.")
        elif not self._ours(given.get("resource"), address):
            wish["wrong"] = ("invalid_target", "That resource isn't this Box Beacon.")
        return wish

    @staticmethod
    def _ours(resource: str | None, address: str) -> bool:
        """Whether what's asked for is this Box Beacon. Leaving it out is fine: there's nothing else here."""
        return resource is None or resource.casefold().rstrip("/") in (address, address + ADDRESS)

    @staticmethod
    def back_to(wish: dict, **said) -> str:
        """The address to send the browser back to, with an answer on the end. Who's answering is always said, so an assistant can't be given one from somewhere else."""
        said |= {"iss": wish["address"], **({"state": wish["state"]} if wish["state"] is not None else {})}
        return f"{wish['back']}{'&' if urlsplit(wish['back']).query else '?'}{urlencode(said)}"

    def allow(self, wish: dict, by: str, name: str, lasts: str, now: float | None = None) -> str:
        """An admin said yes. Returns where to send the browser, with a code."""
        now = now or time.time()
        if lasts not in NAMES:
            raise ValueError("Choose how long it may look.")
        self.codes = {k: v for k, v in self.codes.items() if v["ends"] > now}
        while len(self.codes) >= MOST_CODES:
            self.codes.pop(next(iter(self.codes)))
        code = secrets.token_urlsafe(32)
        self.codes[print_of(code)] = {**wish, "by": by, "name": " ".join(name.split())[:40] or "AI assistant", "lasts": lasts, "ends": now + CODE_LASTS}
        return self.back_to(wish, code=code)

    # ------------------------------------------------------------------ step 5: the key
    def swap(self, given: dict, address: str, now: float | None = None) -> str:
        """A code for a key. Each code works once. One that's used twice may have been stolen, so the key it gave stops working."""
        now = now or time.time()
        if given.get("grant_type") != "authorization_code":
            raise Refusal("unsupported_grant_type", "Only authorization_code is offered.")
        self._known(given.get("client_id"))
        mark = print_of(given.get("code", ""))
        self.used = {k: v for k, v in self.used.items() if v[1] > now}
        if mark in self.used:
            try:
                self.assistants.remove(self.used.pop(mark)[0])
            except KeyError:
                pass  # it was taken off the list already
        agreed = self.codes.pop(mark, None)
        right = (agreed and agreed["ends"] > now and agreed["number"] == given.get("client_id") and given.get("redirect_uri", agreed["back"]) == agreed["back"] and agreed["address"] == address
                 and SECRET.match(given.get("code_verifier", "")) and hmac.compare_digest(print_of(given["code_verifier"]), agreed["print"]))
        if not right:
            raise Refusal("invalid_grant", "That code doesn't work, or has been used. Sign in again.")
        if not self._ours(given.get("resource"), address):
            raise Refusal("invalid_target", "That resource isn't this Box Beacon.")
        # The same assistant signing in again takes the place of what it had.
        who = print_of(agreed["number"])[:16]
        for old in [k["id"] for k in self.assistants.keys.all if k.get("number") == who]:
            self.assistants.remove(old)
        entry, key = self.assistants.make(self.assistants.spare_name(agreed["name"]), agreed["by"], agreed["lasts"], where=agreed["place"] or "this computer", number=who)
        self.used[mark] = (entry["id"], now + 10 * 60)
        return key


def routes(sign_ins: SignIns, page) -> APIRouter:
    """The addresses. `page(title, message, button, status)` draws a small page like the sign-in one."""
    api = APIRouter()
    quiet = {"Cache-Control": "no-store"}

    @api.get(ABOUT_ADDRESS)
    @api.get(ABOUT_ADDRESS + ADDRESS)
    async def about_address(request: Request):
        """Step 1: what /mcp is, and who signs people in for it."""
        address = own_address(request)
        return JSONResponse({"resource": address + ADDRESS, "resource_name": "Box Beacon", "authorization_servers": [address], "scopes_supported": [LOOK], "bearer_methods_supported": ["header"]}, headers=quiet)

    @api.get(ABOUT_SIGNING_IN)
    async def about_signing_in(request: Request):
        """Step 1: how to sign in here."""
        address = own_address(request)
        return JSONResponse({"issuer": address, "authorization_endpoint": address + ALLOW, "token_endpoint": address + TOKEN, "registration_endpoint": address + REGISTER,
                             "response_types_supported": ["code"], "response_modes_supported": ["query"], "grant_types_supported": ["authorization_code"], "code_challenge_methods_supported": ["S256"],
                             "token_endpoint_auth_methods_supported": ["none"], "scopes_supported": [LOOK], "authorization_response_iss_parameter_supported": True}, headers=quiet)

    @api.post(REGISTER)
    async def register(request: Request):
        """Step 2: an assistant introduces itself."""
        try:
            return JSONResponse(sign_ins.register(await json_object(request, MOST_SENT)), status_code=201, headers=quiet)
        except Refusal as why:
            return JSONResponse({"error": why.code, "error_description": str(why)}, status_code=400, headers=quiet)

    def look_at(request: Request, query: str):
        """What's being asked, or the page or the way back that says why not."""
        try:
            wish = sign_ins.asked(query, own_address(request))
        except (Refusal, ValueError) as why:
            words = str(why) if isinstance(why, Refusal) else "It didn't say who it is."
            return None, page("That didn't work", f"<p>{escape(words)}</p>", status=400)
        if wish["wrong"]:
            return None, RedirectResponse(sign_ins.back_to(wish, error=wish["wrong"][0], error_description=wish["wrong"][1]), status_code=303, headers=quiet)
        return wish, None

    def question(wish: dict, query: str, wrong: str = "", status: int = 200):
        """The page an admin decides on."""
        whose = f"Something at <strong>{escape(wish['place'])}</strong>" if wish["place"] else "A program on <strong>the computer you're using now</strong>"
        choices = "".join(f'<option value="{key}"{" selected" if key == "day" else ""}>{words}</option>' for key, words in NAMES.items())
        return page("Let this assistant look?", f"""{f'<p class="wrong" role="alert">{escape(wrong)}</p>' if wrong else ''}<p>{whose} wants to connect to your Box Beacon{f", and calls itself <strong>{escape(wish['name'])}</strong>" if wish['name'] else ""}.</p>
<p><strong>Only say yes if you started this yourself, just now.</strong></p>
<form method="post" action="{ALLOW}"><input type="hidden" name="asked" value="{escape(query)}">
<label>What do you call it?<input type="text" name="name" maxlength="40" value="{escape(wish['name'])}" required></label>
<label>How long may it look?<select name="lasts">{choices}</select></label>
<button class="go">Allow it to look</button></form>
<p style="margin-top:12px"><a class="go plain" href="{escape(sign_ins.back_to(wish, error='access_denied', error_description='The person said no.'))}">No</a></p>
<p>It can read logs, readings, events, issues, and what's on your network. It can't change anything, and is never told a password. What it reads goes to the company that runs it.</p>
<p>You can stop it at any time in Settings, AI assistants.</p>""", status=status)

    @api.get(ALLOW)
    async def ask(request: Request):
        """Step 3: the page. app/main.py has made sure an admin is looking at it."""
        wish, answer = look_at(request, request.url.query)
        return answer or question(wish, request.url.query)

    @api.post(ALLOW)
    async def allow(request: Request):
        """Step 4: the admin said yes."""
        given = dict(parse_qsl((await read_body(request, MOST_SENT)).decode(errors="ignore"), keep_blank_values=True))
        wish, answer = look_at(request, given.get("asked", ""))
        if answer:
            return answer
        name = given.get("name", "")
        if not name.strip() or len(name) > 40 or re.search(r"[\x00-\x1f<>]", name):
            return question(wish, given["asked"], "Give it a name of 1 to 40 characters.", status=400)
        try:
            back = sign_ins.allow(wish, request.state.user["name"], name, given.get("lasts", ""))
        except ValueError as why:
            return question(wish, given["asked"], str(why), status=400)
        request.state.named = name  # for the change log
        return RedirectResponse(back, status_code=303, headers=quiet)

    @api.post(TOKEN)
    async def token(request: Request):
        """Step 5: a code for a key."""
        given = dict(parse_qsl((await read_body(request, MOST_SENT)).decode(errors="ignore"), keep_blank_values=True))
        kind, _, rest = request.headers.get("authorization", "").partition(" ")
        if kind.casefold() == "basic" and "client_id" not in given:  # some put their number there, with no password after it
            try:
                given["client_id"] = unquote_plus(base64.b64decode(rest, validate=True).decode().partition(":")[0])
            except (binascii.Error, ValueError):
                pass  # refused below, for having no number
        try:
            key = sign_ins.swap(given, own_address(request))
        except (Refusal, ValueError) as why:
            code = why.code if isinstance(why, Refusal) else "invalid_request"
            return JSONResponse({"error": code, "error_description": str(why)}, status_code=401 if code == "invalid_client" else 400, headers=quiet)
        return JSONResponse({"access_token": key, "token_type": "Bearer", "scope": LOOK}, headers={**quiet, "Pragma": "no-cache"})

    return api
