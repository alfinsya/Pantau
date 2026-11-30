"""Local service health; no credentials in command lines or output."""

import os
import sys
from urllib.request import Request, urlopen

from entrypoint import configure

configure()
if len(sys.argv)>1 and sys.argv[1]=="worker":
    from sqlalchemy import text
    from pantau.database import make_engine
    from pantau.settings import Settings
    settings=Settings(_env_file=None)
    engine=make_engine(settings.worker_database_url.get_secret_value())
    with engine.connect() as conn:
        fresh=conn.execute(text("SELECT 1 FROM runtime_heartbeats WHERE service='worker' AND observed_at>now()-interval '90 seconds' LIMIT 1")).first()
    engine.dispose()
    raise SystemExit(0 if fresh else 1)
request=Request("http://127.0.0.1:8000/health/ready",headers={"Host":os.environ["PRODUCTION_HOST"]})
with urlopen(request,timeout=4) as response:
    raise SystemExit(0 if response.status==200 else 1)
