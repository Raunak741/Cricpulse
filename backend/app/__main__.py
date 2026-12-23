"""Start the server: `python -m app [--host H] [--port P]`. One process; scale with more of them and REDIS_URL."""

from __future__ import annotations

import argparse
import os

import uvicorn


def main() -> None:
    a = argparse.ArgumentParser(prog="python -m app")
    a.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    a.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    a.add_argument("--log-level", default="info")
    o = a.parse_args()
    uvicorn.run(
        "app.main:app",
        host=o.host,
        port=o.port,
        log_level=o.log_level,
        ws="app.sockets:Protocol",
        ws_max_size=16 * 1024,  # fans only ever send pings and a token
        ws_max_queue=16,
        timeout_keep_alive=120,  # longer than a proxy keeps idle connections, or it meets a closed one (502)
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    main()
