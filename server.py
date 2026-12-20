"""Overdraw lobby server: counts who is playing what, finds matches and passes messages between the players of a match.

It never sees a password, stores nothing, and forgets a match the moment it ends. Needs Python 3.10 or newer and `pip install websockets`.
"""
import asyncio
import json
import os
import secrets
import time
from collections import Counter
from http import HTTPStatus
import websockets
from websockets.asyncio.server import serve

SEATS, MODES = 8, ("koth", "elim")
MAXMSG, MAXCONN, MAXPERIP = 1 << 18, 400, 12
RATE, BURST = 150., 400.                # messages a second one player may send
T0 = time.time()


class Player:
    def __init__(s, ws, ip):
        s.ws, s.ip, s.proto, s.name = ws, ip, None, "Player"
        s.table, s.pid, s.tries = None, None, 0
        s.tokens, s.last = BURST, time.monotonic()
        s.q = asyncio.Queue(maxsize=500)

    def send(s, m):
        try:
            s.q.put_nowait(m if isinstance(m, str) else json.dumps(m, separators=(",", ":")))
        except asyncio.QueueFull:       # hopelessly behind
            asyncio.ensure_future(s.ws.close())

    def allowed(s):
        now = time.monotonic()
        s.tokens = min(BURST, s.tokens + (now - s.last) * RATE)
        s.last = now
        s.tokens -= 1
        return s.tokens > 0


LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # nothing that looks like something else


def new_code():
    while True:
        c = "".join(secrets.choice(LETTERS) for _ in range(5))
        if all(t.code != c for t in tables):
            return c


class Table:
    def __init__(s, lead, mode, fill, public=True, seats=SEATS):
        s.public, s.size, s.code = public, seats, new_code()
        s.lead, s.mode, s.fill, s.proto = lead, mode, fill, lead.proto
        s.open, s.seats = True, {0: lead}


players, tables, ips = set(), [], Counter()


def counts(proto):
    c = {f"{m}/{f}": 0 for m in MODES for f in (0, 1)}
    for t in tables:
        if t.proto == proto:
            k = f"{t.mode}/{t.fill}"
            if k in c:
                c[k] += len(t.seats)
    return c


def leave(p):
    t, p.table = p.table, None
    if t is None:
        return
    if t.lead is p:
        if t in tables:
            tables.remove(t)
        for i, q in t.seats.items():
            if q is not p:
                q.table = None
                q.send(["gone"])
    else:
        t.seats.pop(p.pid, None)
        t.lead.send(["out", p.pid])


def find(p, name, mode, fill):
    leave(p)
    p.name = clean(name)
    if mode not in MODES:
        return
    fill = int(bool(fill))
    L = [t for t in tables if t.public and t.open and t.mode == mode and t.fill == fill and t.proto == p.proto and len(t.seats) < SEATS]
    if L:
        sit(p, max(L, key=lambda t: len(t.seats)))      # fullest table first
    else:
        p.table, p.pid = Table(p, mode, fill), 0
        tables.append(p.table)
        p.send(["lead", p.table.code])


def sit(p, t):
    p.pid = next(i for i in range(1, t.size) if i not in t.seats)
    t.seats[p.pid], p.table = p, t
    p.send(["join", p.pid, int(t.public)])
    t.lead.send(["in", p.pid, p.name])


def clean(name):
    return "".join(c for c in str(name) if c.isprintable())[:14] or "Player"


def host(p, name, mode, fill, seats):
    """A private table: only people with the code get in."""
    leave(p)
    p.name = clean(name)
    if mode not in (*MODES, "coop"):
        return
    p.table, p.pid = Table(p, mode, int(bool(fill)), False, max(2, min(SEATS, int(seats)))), 0
    tables.append(p.table)
    p.send(["room", p.table.code])


def enter(p, code, name, game):
    leave(p)
    p.name = clean(name)
    p.tries += 1
    t = next((t for t in tables if t.code == str(code).upper()[:8]), None) if p.tries < 40 else None
    if t is None:
        why = "No table has that code. Is the host still waiting?"
    elif t.proto != p.proto:
        why = "You have different versions of the game"
    elif (t.mode == "coop") != (game == "coop"):
        why = "That code is for " + ("co-op" if t.mode == "coop" else "Versus")
    elif not t.open or len(t.seats) >= t.size:
        why = "That game is full" if t.open else "That match has already started"
    else:
        return sit(p, t)
    p.send(["noroom", why])


def handle(p, m):
    k, t = m[0], p.table
    if k == "hello":
        p.proto = str(m[1])[:40]
        p.send(["counts", counts(p.proto)])
    elif p.proto is None:
        return
    elif k == "find":
        find(p, m[1], m[2], m[3])
    elif k == "host":
        host(p, m[1], m[2], m[3], m[4])
    elif k == "enter":
        enter(p, m[1], m[2], m[3])
    elif k == "leave":
        leave(p)
    elif t is None:
        return
    elif k == "up" and p is not t.lead and isinstance(m[1], list):
        t.lead.send(["m", p.pid, m[1]])
    elif p is not t.lead:
        return
    elif k == "all" and isinstance(m[1], list):
        s = json.dumps(["m", 0, m[1]], separators=(",", ":"))
        skip = m[2] if len(m) > 2 else None
        for i, q in t.seats.items():
            if i and i != skip:
                q.send(s)
    elif k == "to" and isinstance(m[2], list):
        q = t.seats.get(m[1])
        if q is not None and q is not p:
            q.send(["m", 0, m[2]])
    elif k == "open":
        t.open = bool(m[1])
    elif k == "kick":
        q = t.seats.get(m[1])
        if q is not None and q is not p:
            t.seats.pop(m[1])
            q.table = None
            q.send(["gone"])


async def writer(p):
    while True:
        await p.ws.send(await p.q.get())


def address(ws):
    f = ws.request.headers.get("X-Forwarded-For", "")       # hosts put a proxy in front
    return f.split(",")[0].strip()[:64] if f else str(ws.remote_address[0])


async def client(ws):
    ip = address(ws)
    if len(players) >= MAXCONN or ips[ip] >= MAXPERIP:
        return await ws.close(1013, "full")
    p = Player(ws, ip)
    players.add(p)
    ips[ip] += 1
    w = asyncio.ensure_future(writer(p))
    try:
        async for raw in ws:
            if not p.allowed():
                break
            try:
                m = json.loads(raw)
                if isinstance(m, list) and m and isinstance(m[0], str):
                    handle(p, m)
            except (ValueError, TypeError, IndexError, KeyError, RecursionError):
                continue
    except websockets.ConnectionClosed:
        pass
    finally:
        w.cancel()
        leave(p)
        players.discard(p)
        ips[ip] -= 1
        if ips[ip] <= 0:
            del ips[ip]


async def ticker():
    while True:
        await asyncio.sleep(3)
        for proto in {p.proto for p in players if p.proto}:
            s = json.dumps(["counts", counts(proto)], separators=(",", ":"))
            for p in players:
                if p.proto == proto and (p.table is None or not p.table.seats or len(p.table.seats) < 2):
                    p.send(s)


def page(conn, request):
    """Anyone who opens the address in a browser sees that it is alive."""
    if request.headers.get("Upgrade", "").lower() != "websocket":
        r = conn.respond(HTTPStatus.OK, f"Overdraw lobby server. {len(players)} online, {len(tables)} tables, up {int(time.time() - T0) // 60} minutes.\n")
        return r


async def main():
    port = int(os.environ.get("PORT", 8765))
    async with serve(client, "", port, max_size=MAXMSG, process_request=page, ping_interval=20, ping_timeout=30, compression="deflate"):
        print(f"Overdraw lobby server on port {port}", flush=True)
        await ticker()


if __name__ == "__main__":
    asyncio.run(main())
