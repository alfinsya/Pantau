"""TEST_ONLY worker and local readiness endpoint; refuses the normal database."""

import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import urlopen

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

from pantau.database import make_engine
from pantau.settings import PRODUCT, Settings
from pantau.worker import check_worker, run_once


def main():
    values = dotenv_values(PRODUCT / ".env")
    worker_url = values["TEST_WORKER_DATABASE_URL"]
    for value in (worker_url, values["TEST_DATABASE_URL"]):
        url = make_url(value)
        assert url.host == "127.0.0.1" and url.port == 55432 and url.database == "pantau_test"
    # The test API initializes/truncates test data before reporting ready.
    for _ in range(120):
        try:
            with urlopen("http://127.0.0.1:8001/health/ready", timeout=1) as response:
                if response.status == 200:
                    break
        except OSError:
            time.sleep(0.5)
    else:
        raise SystemExit("API TEST_ONLY belum siap.")
    engine = make_engine(worker_url)
    settings = Settings(
        app_env="test",
        database_url=values["TEST_DATABASE_URL"],
        session_secret=("TEST_ONLY_BROWSER_RUNTIME_" + "x" * 64)
        if os.environ.get("PANTAU_BROWSER_V2") == "1"
        else "TEST_ONLY_WORKER_" + "x" * 40,
        worker_lease_seconds=10,
    )
    with engine.connect() as conn:
        check_worker(conn)
    if os.environ.get("PANTAU_BROWSER_V2") == "1":
        from v2_external_fixtures import install

        install()

    class Ready(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"TEST_ONLY worker ready")

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 8002), Ready)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        while True:
            if os.environ.get("PANTAU_BROWSER_V2") == "1":
                from pantau.operations_worker import schedule_once

                schedule_once(engine)
            if not run_once(engine, settings):
                from pantau.ml_v2 import run_once as ml_once

                if not ml_once(engine):
                    from pantau.operations_worker import run_once as operation

                    if not operation(engine, settings):
                        time.sleep(0.2)
    finally:
        server.shutdown()
        engine.dispose()


if __name__ == "__main__":
    main()
