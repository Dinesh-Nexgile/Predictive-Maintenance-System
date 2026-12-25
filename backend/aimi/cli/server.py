"""The controller can ask uvicorn to drain without interrupting a transaction."""

import asyncio
import sys
from pathlib import Path

import uvicorn

from aimi.api import create_app
from aimi.core.logs import configure


async def serve(home: Path, stop: Path, port: int, site: Path):
    configure(home / "logs", "api")
    app = create_app(home / "aimi.db", site)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            server_header=False,
            ws="none",
        )
    )

    async def monitor():
        while not stop.exists():
            await asyncio.sleep(0.2)
        server.should_exit = True

    watch = asyncio.create_task(monitor())
    try:
        await server.serve()
    finally:
        watch.cancel()


if __name__ == "__main__":
    asyncio.run(serve(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4])))
