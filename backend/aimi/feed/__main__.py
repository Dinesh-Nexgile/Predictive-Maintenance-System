"""Paused HTTP client. No database connection or application imports."""

import json
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path


def serve(port: int, stop: Path):
    pulse = stop.parent / "feed.pulse"
    try:
        while not stop.exists():
            client = HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                client.request("GET", "/health")
                response = client.getresponse()
                if response.status == 200 and json.load(response)["db"] == "ok":
                    pulse.touch()
            except OSError, ValueError, HTTPException, KeyError:
                pass
            finally:
                client.close()
            for _ in range(10):
                if stop.exists():
                    return
                time.sleep(0.1)
    finally:
        pulse.unlink(missing_ok=True)


if __name__ == "__main__":
    serve(int(sys.argv[1]), Path(sys.argv[2]))
