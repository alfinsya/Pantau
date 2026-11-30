"""Generate independent deployment system secrets; never account passwords or stdout secrets."""

import os
import secrets
from pathlib import Path


def main():
    folder = Path(__file__).resolve().parents[1] / ".deployment/secrets"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ["postgres_password", "database_admin_password", "database_app_password", "database_worker_password", "session_secret", "credential_secret"]:
        path = folder/name
        if path.exists():
            continue
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(secrets.token_urlsafe(64))
    if os.name == "nt":
        import subprocess
        import getpass
        # Restrict this verified directory only. No removal or recursive filesystem operation.
        subprocess.run(["icacls", str(folder), "/inheritance:r", "/grant:r", f"{getpass.getuser()}:(OI)(CI)F", "SYSTEM:(OI)(CI)F"], check=True, capture_output=True)
    print("Deployment system secrets prepared privately. Existing secrets unchanged; account passwords not generated.")


if __name__ == "__main__":
    main()
