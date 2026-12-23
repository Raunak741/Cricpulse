"""A stand-in Redis for tests on machines without one: real TCP, real pub/sub, Lua through fakeredis.

(fakeredis has its own TCP server, but it never pushes published messages to subscribers.)
"""

import asyncio
import threading

import fakeredis


def encode(x) -> bytes:
    if x is None:
        return b"$-1\r\n"
    if isinstance(x, int):
        return b":%d\r\n" % x
    if isinstance(x, (list, tuple)):
        return b"*%d\r\n" % len(x) + b"".join(map(encode, x))
    b = x if isinstance(x, bytes) else str(x).encode()
    return b"$%d\r\n%s\r\n" % (len(b), b)


class MiniRedis:
    def __init__(self, port: int):
        self.port, self.data, self.subs = port, fakeredis.FakeRedis(), {}
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.ready.wait(5)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.server = self.loop.run_until_complete(asyncio.start_server(self._client, "127.0.0.1", self.port))
        self.ready.set()
        self.loop.run_forever()
        tasks = asyncio.all_tasks(self.loop)
        for t in tasks:
            t.cancel()
        self.loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
        self.loop.close()

    def stop(self):
        self.loop.call_soon_threadsafe(self.server.close)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)

    async def _client(self, r, w):
        try:
            while line := await r.readline():
                args = []
                for _ in range(int(line[1:])):
                    size = int((await r.readline())[1:])
                    args.append((await r.readexactly(size + 2))[:-2])
                self._command(w, args[0].upper(), args[1:])
                await w.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            for s in self.subs.values():
                s.discard(w)

    def _command(self, w, name, args):
        if name == b"HELLO":
            w.write(b"-NOPROTO unsupported protocol version\r\n")
        elif name == b"SUBSCRIBE":
            for i, ch in enumerate(args, 1):
                self.subs.setdefault(ch, set()).add(w)
                w.write(encode([b"subscribe", ch, i]))
        elif name == b"PUBLISH":
            for s in self.subs.get(args[0], ()):
                s.write(encode([b"message", args[0], args[1]]))
            w.write(encode(len(self.subs.get(args[0], ()))))
        elif name == b"EVAL":
            w.write(encode(self.data.eval(args[0], int(args[1]), *args[2:])))
        elif name == b"ZREM":
            w.write(encode(self.data.execute_command(name, *args)))
        else:
            w.write(b"+OK\r\n" if name != b"PING" else b"+PONG\r\n")
