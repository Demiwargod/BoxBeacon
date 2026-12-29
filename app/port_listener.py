"""
Opening an extra port inside Box Beacon's own process.

What it does:
    Box Beacon answers on more than one port: the dashboard (8080), the wall
    screen (8082, and 8445 over HTTPS) and the local HTTPS address (8444). The extra ports are
    opened here, inside the same program, so they share everything the
    dashboard knows. A port can be opened and closed while Box Beacon runs,
    and a port that's already in use becomes a message in Settings instead of
    stopping Box Beacon.

What uses it: app/wall.py (the wall screen) and app/main.py (local HTTPS).
What it needs: uvicorn, which already runs Box Beacon. For HTTPS, an
ssl.SSLContext holding the certificate (see app/local_tls.py).
"""

from __future__ import annotations

import asyncio
import ssl

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.server import ServerState


class PortListener:
    """One extra port, serving one web app."""

    def __init__(self, app, port: int, name: str, env_hint: str, host: str = "0.0.0.0"):
        """Set up, without opening anything yet.

        app       the web app to serve on this port
        port      the port inside the container
        name      a short name for log lines, e.g. "wall"
        env_hint  the .env setting to change if the port is in use
        """
        self.app, self.port, self.name, self.env_hint, self.host = app, port, name, env_hint, host
        self.server: asyncio.base_events.Server | None = None
        self.state = ServerState()
        self.problem = ""
        # One change at a time. If two people saved Settings together, the second would find the
        # port in use, by the first, and lose track of it: open, with nothing able to close it.
        self.turn = asyncio.Lock()

    @property
    def running(self) -> bool:
        """True while the port is open."""
        return self.server is not None

    async def start(self, tls: ssl.SSLContext | None = None) -> None:
        """Open the port (again), with HTTPS when `tls` is given. Problems are kept for Settings, not raised."""
        async with self.turn:
            await self._close()
            await self._open(tls)

    async def stop(self) -> None:
        """Close the port and anything connected to it."""
        async with self.turn:
            await self._close()

    async def _open(self, tls: ssl.SSLContext | None) -> None:
        """The opening itself."""
        try:
            # Each visitor's own address must be used: never take one from a header.
            config = uvicorn.Config(self.app, ws="none", lifespan="off", log_level="warning", proxy_headers=False,
                                    server_header=False)
            config.load()
            loop = asyncio.get_running_loop()
            self.server = await loop.create_server(
                lambda: H11Protocol(config=config, server_state=self.state, app_state={}, _loop=loop),
                host=self.host, port=self.port, ssl=tls)
            self.problem = ""
            print(f"[{self.name}] port open on {self.port}")
        except OSError as problem:
            self.server = None
            self.problem = (f"Port {self.port} couldn't be opened ({problem.strerror or problem}). "
                            f"Another program may be using it: change {self.env_hint} in .env.")
            print(f"[{self.name}] {self.problem}")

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
        print(f"[{self.name}] port closed")
