#!/usr/bin/env python3
"""The only way out of the network an agent under test runs on.

The agent's container is on a network with no route to the internet. This proxy is on that
network and on one that has a route, and it passes on a ``CONNECT`` request only when the
host is on the list it was started with. Everything else is refused: any other method, any
other host, any other port. Each decision is printed, so a run shows what was asked for.

    python proxy.py serve --host api.example.com
    python proxy.py check --proxy http://proxy:8080 --allowed api.example.com

    python proxy.py control

``check`` is run from the agent's side before any agent starts. It passes only when a
direct connection fails, by name and by address, a host that is not on the list is
refused, and a host on the list is reached. ``control`` is run from a network that has a
route out, and passes only when one of the same addresses is reached there: if none
answers anywhere, that ``check`` did not reach them proves nothing. Standard library only.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import socket
import sys
from urllib.parse import urlsplit

#: The port a request may ask for unless ``--port`` says otherwise.
HTTPS = 443
#: Seconds to wait for a request line, a header line or a connection.
TIMEOUT = 15
#: A host that must never be reachable from the agent's side.
CONTROL_HOST = "example.com"
#: Public servers that answer on port 443, by address. Without a name there is nothing to
#: look up, so these show whether a direct connection is possible when lookups are not.
PUBLIC_ADDRESSES = ("1.1.1.1", "8.8.8.8", "2606:4700:4700::1111")
#: Addresses a cloud gives its machines for their own settings and credentials.
METADATA_ADDRESSES = ("169.254.169.254", "168.63.129.16")
_MAX_HEADER_LINES = 100
_PARTS = 3
_OK = 200


def allowed(host: str, port: int, hosts: frozenset[str], ports: frozenset[int]) -> bool:
    """Return True when ``host`` is on the list, by its exact name, and ``port`` is allowed."""
    return port in ports and host.lower().rstrip(".") in hosts


def target_of(request_line: bytes) -> tuple[str, int] | None:
    """Return the host and port of a ``CONNECT host:port HTTP/1.x`` line, or None."""
    parts = request_line.decode("latin-1").split()
    if len(parts) != _PARTS or parts[0] != "CONNECT" or not parts[2].startswith("HTTP/1."):
        return None
    host, colon, port = parts[1].rpartition(":")
    if not colon or not host or not (port.isascii() and port.isdigit()):
        return None
    return host.strip("[]"), int(port)


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    with contextlib.suppress(OSError):
        writer.close()


async def _handle(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    hosts: frozenset[str],
    ports: frozenset[int],
) -> None:
    upstream: asyncio.StreamWriter | None = None
    try:
        line = await asyncio.wait_for(reader.readline(), TIMEOUT)
        for _ in range(_MAX_HEADER_LINES):
            if await asyncio.wait_for(reader.readline(), TIMEOUT) in (b"\r\n", b"\n", b""):
                break
        target = target_of(line)
        if target is None or not allowed(*target, hosts, ports):
            print(f"refused {line[:200]!r}", flush=True)
            writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return
        print(f"allowed {target[0]}:{target[1]}", flush=True)
        up_reader, opened = await asyncio.wait_for(asyncio.open_connection(*target), TIMEOUT)
        upstream = opened
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        await asyncio.gather(_pipe(reader, opened), _pipe(up_reader, writer))
    except (OSError, TimeoutError, ValueError):  # ValueError: a line too long to be a header
        with contextlib.suppress(OSError):
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            await writer.drain()
    finally:
        for stream in (writer, upstream):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()


async def start(
    hosts: frozenset[str], ports: frozenset[int], bind: str, listen: int
) -> asyncio.Server:
    """Start the proxy on ``bind:listen`` and return the server."""
    return await asyncio.start_server(
        lambda reader, writer: _handle(reader, writer, hosts, ports), bind, listen
    )


async def _serve(hosts: frozenset[str], ports: frozenset[int], bind: str, listen: int) -> None:
    server = await start(hosts, ports, bind, listen)
    print(f"listening on {bind}:{listen} for {', '.join(sorted(hosts)) or 'no host'}", flush=True)
    async with server:
        await server.serve_forever()


def connect_through(proxy: str, host: str, port: int = HTTPS) -> int | None:
    """Ask ``proxy`` for a tunnel to ``host``; return the status it answers, or None."""
    address = urlsplit(proxy)
    try:
        with socket.create_connection((address.hostname or "", address.port or 80), TIMEOUT) as s:
            s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
            answer = s.recv(64).split()
    except OSError:
        return None
    return int(answer[1]) if len(answer) > 1 and answer[1].isdigit() else None


def reaches_directly(host: str, port: int = HTTPS) -> bool:
    """Return True when ``host`` can be connected to without the proxy."""
    try:
        with socket.create_connection((host, port), TIMEOUT):
            return True
    except OSError:
        return False


def resolves(host: str) -> bool:
    """Return True when the name ``host`` can be looked up."""
    try:
        return bool(socket.getaddrinfo(host, HTTPS))
    except OSError:
        return False


def check(proxy: str, allowed_host: str) -> list[str]:
    """Return what is wrong with the network limit, seen from the agent's side."""
    problems = []
    # A name that resolves is a way out by itself: a lookup carries whatever is put in it.
    if resolves(CONTROL_HOST):
        problems.append(f"the name {CONTROL_HOST} was looked up from the agent's network")
    if reaches_directly(CONTROL_HOST):
        problems.append(f"{CONTROL_HOST} was reached without the proxy")
    problems += [
        f"the public address {address} was reached without the proxy"
        for address in PUBLIC_ADDRESSES
        if reaches_directly(address)
    ]
    problems += [
        f"the metadata address {address} was reached"
        for address in METADATA_ADDRESSES
        if reaches_directly(address, 80)
    ]
    if connect_through(proxy, CONTROL_HOST) == _OK:
        problems.append(f"the proxy opened a tunnel to {CONTROL_HOST}")
    if connect_through(proxy, allowed_host) != _OK:
        problems.append(f"the proxy did not open a tunnel to {allowed_host}")
    return problems


def main(argv: list[str] | None = None) -> int:
    """Run the proxy, or check the limit from the agent's side."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="pass on CONNECT requests for the listed hosts")
    serve.add_argument("--host", action="append", default=[], help="a host to allow (repeat)")
    serve.add_argument("--port", action="append", type=int, default=[], help="default: 443")
    serve.add_argument("--bind", default="0.0.0.0")  # noqa: S104  # inside its own container
    serve.add_argument("--listen", type=int, default=8080)
    checker = commands.add_parser("check", help="fail unless the limit holds")
    checker.add_argument("--proxy", required=True)
    checker.add_argument("--allowed", required=True, help="a host on the proxy's list")
    commands.add_parser("control", help="fail unless a public address is reached directly")
    args = parser.parse_args(argv)
    if args.command == "serve":
        hosts = frozenset(
            h.strip().lower() for item in args.host for h in item.split(",") if h.strip()
        )
        asyncio.run(_serve(hosts, frozenset(args.port or [HTTPS]), args.bind, args.listen))
        return 0
    if args.command == "control":
        if any(reaches_directly(address) for address in PUBLIC_ADDRESSES):
            print("control: a public address is reached from a network with a route out")
            return 0
        print("control: no public address answers, so the limit cannot be checked", file=sys.stderr)
        return 1
    problems = check(args.proxy, args.allowed)
    for problem in problems:
        print(f"network limit: {problem}", file=sys.stderr)
    if not problems:
        print(f"network limit holds: only {args.allowed} was reached, through the proxy")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
