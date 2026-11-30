"""Training subprocess supervision: wall time, memory, cancellation and sanitized failures."""

import json
import os
import subprocess
import sys
import time

from sqlalchemy import text


def isolated_calculate(rows, job, engine, table="analytical_runs"):
    import psutil

    if table not in {"analytical_runs", "operation_jobs"}:
        raise ValueError("INVALID_JOB_TABLE")

    payload = json.dumps(
        {"rows": rows, "kind": job["kind"], "config": job["config"]}, allow_nan=False
    ).encode()
    if len(payload) > 64_000_000:
        raise ValueError("TRAINING_INPUT_LIMIT")
    environment = os.environ.copy()
    environment.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    child = subprocess.Popen(
        [sys.executable, "-m", "pantau.ml_process"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=environment,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    start = time.monotonic()
    first = True
    try:
        while True:
            try:
                output, _ = child.communicate(input=payload if first else None, timeout=1)
                break
            except subprocess.TimeoutExpired:
                first = False
                from pantau.monitoring import worker_heartbeat

                worker_heartbeat(engine)
                if time.monotonic() - start > 180:
                    raise ValueError("TRAINING_TIMEOUT")
                try:
                    if psutil.Process(child.pid).memory_info().rss > 2_000_000_000:
                        raise ValueError("TRAINING_MEMORY_LIMIT")
                except psutil.NoSuchProcess:
                    pass
                with engine.connect() as conn:
                    status = conn.execute(
                        text(f"SELECT status FROM {table} WHERE id=:id"), {"id": job["id"]}
                    ).scalar_one()
                if status == "cancelled":
                    raise ValueError("TRAINING_CANCELLED")
        if child.returncode or len(output) > 64_000_000:
            raise ValueError("TRAINING_PROCESS_FAILED")
        result = json.loads(output)
        if "error" in result:
            raise ValueError(result["error"])
        return result["result"]
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=5)


def main():
    try:
        if os.name != "nt":
            import resource

            resource.setrlimit(resource.RLIMIT_AS, (3_000_000_000, 3_000_000_000))
            resource.setrlimit(resource.RLIMIT_CPU, (150, 160))
        from threadpoolctl import threadpool_limits

        from pantau.ml_v2 import calculate

        value = json.loads(sys.stdin.buffer.read(64_000_001))
        with threadpool_limits(limits=1):
            if value["kind"] == "prepare":
                from pantau.preparation import apply_steps

                rows, history = apply_steps(value["rows"], value["config"]["steps"])
                result = {"rows": rows, "history": history}
            else:
                result = calculate(value["rows"], value["kind"], value["config"])
        output = {"result": result}
        encoded = json.dumps(output, allow_nan=False)
    except Exception as exc:
        from pantau.errors import ApiError

        # Never emit library exception values, rows, target values or paths.
        code = (
            str(exc)
            if isinstance(exc, ValueError)
            and str(exc).replace("_", "").isalnum()
            and str(exc).isupper()
            and len(str(exc)) <= 80
            else "TRAINING_FAILED"
        )
        encoded = json.dumps({"error": exc.code if isinstance(exc, ApiError) else code})
    sys.stdout.buffer.write(encoded.encode())


if __name__ == "__main__":
    main()
