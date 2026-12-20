import argparse
import os
import socket
import tempfile
import threading
import webbrowser
from pathlib import Path

import httpx
import uvicorn


def run(*, check: bool) -> int:
    stop = threading.Event()
    passed = False
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        address = f"http://127.0.0.1:{port}/"
        server = uvicorn.Server(uvicorn.Config("catalogbatcher.app:app", host="127.0.0.1", port=port, access_log=False))

        def on_start() -> None:
            nonlocal passed
            while not server.started:
                if stop.wait(0.05):
                    return
            if not check:
                print(f"CatalogBatcher: {address} (Ctrl+C to stop)", flush=True)
                webbrowser.open(address)
                return
            try:
                response = httpx.get(address, timeout=5, trust_env=False)
                passed = response.status_code == 200 and "Importar produtos" in response.text
                if passed:
                    print("CatalogBatcher launcher check passed.", flush=True)
            except httpx.RequestError as error:
                print(f"CatalogBatcher launcher check failed: {error}", flush=True)
            finally:
                server.should_exit = True

        worker = threading.Thread(target=on_start, daemon=True)
        worker.start()
        try:
            server.run(sockets=[listener])
        except KeyboardInterrupt:
            return int(check)
        finally:
            stop.set()
            if check:
                worker.join(timeout=6)
    return int(not server.started or (check and not passed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start CatalogBatcher locally.")
    parser.add_argument("--check", action="store_true", help="Verify startup without opening a browser")
    if parser.parse_args().check:
        with tempfile.TemporaryDirectory(prefix="catalogbatcher-check-") as directory:
            os.environ["CATALOGBATCHER_DB"] = str(Path(directory) / "catalog.sqlite3")
            raise SystemExit(run(check=True))
    raise SystemExit(run(check=False))
