"""
The encrypted door that Windows and Mac agents report through.

What it does:
    Listens on its own port (8443 unless changed) using mutual TLS: Box Beacon
    shows its certificate to the PC, and the PC must show a certificate signed
    by the agent key, or the connection is refused before a single byte of a
    report is read. Each request then carries the PC's certificate, so
    app/secure_agents.py can tell which PC it is and refuse removed ones.

    Routes on this port (nothing else is served here):
        GET  /v1/hello    the PC checks the connection works
        POST /v1/report   the PC sends its hardware readings, or only what has changed since last time
        POST /v1/renew    the PC asks for a new certificate before its old one runs out
        POST /v1/updates  the update helper on a machine asks if it's its turn, and says how it went
        POST /v1/updates/renew   the same as /v1/renew, for a helper
    A certificate only opens its own doors: an agent's can't ask about updates,
    and a helper's can't send readings.

What uses it: app/main.py starts and stops it.
What it needs: uvicorn's h11 protocol (installed with uvicorn), and the
certificate files made by app/secure_agents.py.
"""

from __future__ import annotations

import asyncio
import ssl
import time

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.server import ServerState

from .incoming import json_object
from .secure_agents import AgentError, SecureAgents
from .update_helpers import UpdateHelpers

MAX_REPORT_BYTES = 256 * 1024


class CertificateProtocol(H11Protocol):
    """uvicorn's normal HTTP handling, plus: hand each request the PC's certificate.

    By the time connection_made runs, the encrypted handshake has finished and
    the PC's certificate has been checked, so it can be read from the connection.
    """

    def connection_made(self, transport) -> None:
        """Wrap the app so every request on this connection carries the PC's certificate."""
        super().connection_made(transport)
        ssl_object = transport.get_extra_info("ssl_object")
        certificate = ssl_object.getpeercert(binary_form=True) if ssl_object else None
        inner = self.app

        async def with_certificate(scope, receive, send):
            """Add the certificate to the request, where the routes below look for it."""
            scope.setdefault("extensions", {})["tls"] = {"client_cert": certificate}
            await inner(scope, receive, send)

        self.app = with_certificate


def build_app(secure: SecureAgents, on_report, helpers: UpdateHelpers | None = None, on_updates=None) -> FastAPI:
    """The small web app behind the agent port.

    `on_report(pc, message, received)` keeps a report and gives the answer for
    the PC, or None if the message only holds changes to a report it hasn't got.
    `on_updates(helper, message, received)` does the same for an update helper.
    """
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def whose(request: Request, who_is) -> dict:
        """Whose certificate came with this request, or a refusal saying why."""
        certificate = request.scope.get("extensions", {}).get("tls", {}).get("client_cert")
        try:
            return who_is(certificate)
        except AgentError as problem:
            raise HTTPException(problem.status, str(problem))

    def which_pc(request: Request) -> dict:
        """The PC that's asking."""
        return whose(request, secure.who_is)

    @api.get("/v1/hello")
    async def hello(request: Request):
        """Lets the installer check the encrypted connection works end to end."""
        pc = which_pc(request)
        return {"ok": True, "name": pc["name"]}

    @api.post("/v1/report")
    async def report(request: Request):
        """A PC's hardware readings. Tells the PC when to renew its certificate."""
        pc = which_pc(request)
        message = await json_object(request, MAX_REPORT_BYTES)
        received = time.time()
        answer = on_report(pc, message, received)
        if answer is None:
            raise HTTPException(409, "Send a full report.")
        return {"ok": True, "renew": secure.renew_due(pc, received), **answer}

    @api.post("/v1/renew")
    async def renew(request: Request):
        """A new certificate for a PC that is already trusted."""
        pc = which_pc(request)
        payload = await json_object(request, MAX_REPORT_BYTES)
        try:
            return {"certificate": secure.renew(pc, payload.get("csr", ""))}
        except AgentError as problem:
            raise HTTPException(problem.status, str(problem))

    if helpers:
        @api.post("/v1/updates")
        async def updates(request: Request):
            """An update helper says how its machine is, and is told whether it's its turn."""
            helper = whose(request, helpers.who_is)
            message = await json_object(request, MAX_REPORT_BYTES)
            received = time.time()
            return {"renew": helpers.renew_due(helper, received), **on_updates(helper, message, received)}

        @api.post("/v1/updates/renew")
        async def renew_helper(request: Request):
            """A new certificate for a helper that is already trusted."""
            helper = whose(request, helpers.who_is)
            payload = await json_object(request, MAX_REPORT_BYTES)
            try:
                return {"certificate": helpers.renew(helper, payload.get("csr", ""))}
            except AgentError as problem:
                raise HTTPException(problem.status, str(problem))

    return api


def make_ssl_context(secure: SecureAgents) -> ssl.SSLContext:
    """Mutual TLS: show Box Beacon's certificate, and insist on one signed by the agent key."""
    cert_file, key_file, ca_file = secure.server_certificate_files()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # Tickets let a program that comes straight back skip a step. Agents start afresh each time and
    # throw them away, so leaving them out makes every report about a fifth smaller.
    context.options |= ssl.OP_NO_TICKET
    context.num_tickets = 0
    context.load_cert_chain(cert_file, key_file)
    context.load_verify_locations(cafile=str(ca_file))
    context.verify_mode = ssl.CERT_REQUIRED
    return context


class AgentListener:
    """Starts and stops the agent port inside Box Beacon's own process.

    It doesn't use uvicorn.Server, because that one listens for Ctrl+C itself
    and quits the whole program if its port is busy. Here a busy port just
    shows as a message in Settings, and the dashboard carries on.
    """

    def __init__(self, secure: SecureAgents, app: FastAPI, host: str = "0.0.0.0", port: int = 8443):
        """`port` is the port inside the container; PCs may use another one mapped to it."""
        self.secure, self.app, self.host, self.port = secure, app, host, port
        self.server: asyncio.base_events.Server | None = None
        self.state = ServerState()
        self.problem = ""
        self.turn = asyncio.Lock()  # one change at a time, as in app/port_listener.py

    @property
    def running(self) -> bool:
        return self.server is not None

    def status(self) -> dict:
        """For the Settings window: is the agent port open, and if not, why."""
        return {"running": self.running, "problem": self.problem}

    async def start(self) -> None:
        """Open the agent port, if secure agents are set up. Problems are kept, not raised."""
        async with self.turn:
            await self._close()
            await self._open()

    async def stop(self) -> None:
        """Close the agent port and any open connections."""
        async with self.turn:
            await self._close()

    async def _open(self) -> None:
        """The opening itself."""
        if not self.secure.is_set_up:
            self.problem = ""
            return
        try:
            context = make_ssl_context(self.secure)
            config = uvicorn.Config(self.app, http=CertificateProtocol, ws="none", lifespan="off", log_level="warning",
                                    proxy_headers=False, server_header=False)
            config.load()
            loop = asyncio.get_running_loop()
            self.server = await loop.create_server(
                lambda: CertificateProtocol(config=config, server_state=self.state, app_state={}, _loop=loop),
                host=self.host, port=self.port, ssl=context)
            self.problem = ""
            print(f"[agents] secure agent port open on {self.port}")
        except OSError as problem:
            self.server = None
            self.problem = (f"Port {self.port} couldn't be opened ({problem.strerror or problem}). "
                            "Another program may be using it: change BOXBEACON_AGENT_PORT in .env.")
            print(f"[agents] {self.problem}")
        except (ValueError, ssl.SSLError) as problem:
            self.server = None
            self.problem = f"The agent certificates couldn't be loaded ({problem}). Use Start over in Settings."
            print(f"[agents] {self.problem}")

    async def _close(self) -> None:
        """The closing itself."""
        if self.server is None:
            return
        self.server.close()
        for connection in list(self.state.connections):
            connection.shutdown()
        try:
            await asyncio.wait_for(self.server.wait_closed(), timeout=5)
        except asyncio.TimeoutError:
            pass
        self.server = None
