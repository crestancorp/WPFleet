"""Sprint 2 close-out probes (task R28).

Re-runs the checks from sprint1_feedback.md against a LIVE uvicorn server, over
real HTTP, exactly as the reviewer did. A green test suite is not proof the
reported defects are gone.

Run with the project virtualenv:

    .venv/Scripts/python.exe scripts/closeout_probes.py

Re-run this before the Sprint 9 real-AWS work (R27) to confirm none of the
Sprint 1 findings have regressed.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
PY = Path(sys.executable)
BASE = "http://127.0.0.1:8123"

USERNAME = "probe_operator"
PASSWORD = "ProbeOperatorPass123!"

results = []


def record(finding, name, passed, detail=""):
    results.append((finding, name, passed, detail))
    mark = "PASS" if passed else "FAIL"
    print(f"[{mark}] {finding:<4} {name}")
    if detail:
        print(f"         {detail}")


def main():
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db_url = f"sqlite+aiosqlite:///{db_path.replace(os.sep, '/')}"

    env = dict(os.environ)
    env["DATABASE_URL"] = db_url
    env["AWS_REGION"] = "us-west-2"
    env["APP_ENV"] = "development"
    env["JOB_RUNNER_ENABLED"] = "true"
    env["PYTHONPATH"] = str(BACKEND)

    # --- schema + bootstrap user -------------------------------------------
    # Built from model metadata rather than alembic: alembic.ini hardcodes
    # sqlalchemy.url, and migrations already have their own test coverage.
    schema_src = (
        "import asyncio, sys\n"
        f"sys.path.insert(0, r'{BACKEND}')\n"
        "from sqlalchemy.ext.asyncio import create_async_engine\n"
        "from app.database import Base\n"
        "import app.models\n"
        "async def go():\n"
        f"    e = create_async_engine('{db_url}')\n"
        "    async with e.begin() as c:\n"
        "        await c.run_sync(Base.metadata.create_all)\n"
        "    await e.dispose()\n"
        "asyncio.run(go())\n"
    )
    subprocess.run([str(PY), "-c", schema_src], cwd=str(BACKEND), env=env,
                   check=True, capture_output=True)
    r = subprocess.run(
        [str(PY), str(REPO / "scripts" / "create_user.py"),
         "--username", USERNAME, "--password", PASSWORD,
         "--database-url", db_url],
        cwd=str(REPO), env=env, capture_output=True, text=True,
    )
    record("H4", "bootstrap script creates the first user",
           r.returncode == 0, r.stdout.strip() or r.stderr.strip())

    # --- start the server ---------------------------------------------------
    server = subprocess.Popen(
        [str(PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8123",
         "--log-level", "warning"],
        cwd=str(BACKEND), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        for _ in range(120):
            try:
                if httpx.get(f"{BASE}/api/health", timeout=1).status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        else:
            out = server.stdout.read() if server.stdout else ""
            raise SystemExit(f"server never came up:\n{out}")

        with httpx.Client(base_url=BASE, timeout=30) as c:
            probe_c1(c)
            token = probe_h1(c)
            probe_c1_positive(c, token)
            probe_h2(c, token)
            probe_c4(c, token)
            probe_m10(c)
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        try:
            os.unlink(db_path)
        except OSError:
            pass

    probe_c3()

    print("\n" + "=" * 72)
    failed = [r for r in results if not r[2]]
    print(f"{len(results) - len(failed)}/{len(results)} probes passed")
    if failed:
        for f in failed:
            print(f"  FAILED: {f[0]} {f[1]} {f[3]}")
        sys.exit(1)
    print("All close-out probes passed.")


def probe_c1(c):
    """C1: every non-auth endpoint must reject an unauthenticated caller."""
    endpoints = [
        ("GET", "/api/audit", None),
        ("GET", "/api/audit/export?format=csv", None),
        ("GET", "/api/workspace/config", None),
        ("PUT", "/api/workspace/config", {"aws_region": "us-east-1", "aws_account_id": "999999999999"}),
        ("GET", "/api/instances", None),
        ("GET", "/api/instances/stats", None),
        ("POST", "/api/discovery/infrastructure", {}),
        ("GET", "/api/discovery/infrastructure/jobs", None),
    ]
    bad = []
    for method, path, payload in endpoints:
        resp = c.request(method, path, json=payload)
        if resp.status_code != 401:
            bad.append(f"{method} {path} -> {resp.status_code}")
    record("C1", "all 8 reviewer-listed endpoints return 401 unauthenticated",
           not bad, "; ".join(bad))


def probe_h1(c):
    """H1: a real login writes an audit row nobody else created."""
    r = c.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    ok = r.status_code == 200 and r.json().get("access_token")
    record("H4", "login succeeds with the bootstrapped account", bool(ok),
           f"status={r.status_code}")
    if not ok:
        return None
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    entries = c.get("/api/audit?action=auth.login", headers=headers).json()
    hit = [e for e in entries if e.get("action") == "auth.login"]
    record("H1", "login endpoint wrote an auth.login audit row",
           len(hit) >= 1 and hit[0].get("actor") == USERNAME,
           f"{len(hit)} row(s), actor={hit[0].get('actor') if hit else None}")

    # Failed login must also be audited.
    c.post("/api/auth/login", json={"username": USERNAME, "password": "wrong-password"})
    failed = c.get("/api/audit?action=auth.login_failed", headers=headers).json()
    record("H1", "failed login wrote an auth.login_failed audit row",
           len(failed) >= 1, f"{len(failed)} row(s)")

    blob = json.dumps(c.get("/api/audit", headers=headers).json())
    record("H1", "no password or token appears anywhere in the audit trail",
           PASSWORD not in blob and token not in blob)
    return token


def probe_c1_positive(c, token):
    if not token:
        return
    headers = {"Authorization": f"Bearer {token}"}
    codes = {p: c.get(p, headers=headers).status_code
             for p in ("/api/audit", "/api/workspace/config", "/api/instances", "/api/instances/stats")}
    record("C1", "the same endpoints return 200 with a valid token",
           all(v == 200 for v in codes.values()), str(codes))


def probe_h2(c, token):
    """H2: the trigger returns 202 immediately rather than blocking."""
    if not token:
        return
    headers = {"Authorization": f"Bearer {token}"}
    start = time.monotonic()
    r = c.post("/api/discovery/infrastructure", json={}, headers=headers)
    elapsed = time.monotonic() - start
    record("H2", "POST /discovery/infrastructure returns 202 promptly",
           r.status_code == 202 and elapsed < 5.0,
           f"status={r.status_code} in {elapsed:.2f}s")

    status = c.get("/api/discovery/infrastructure/status", headers=headers)
    record("H2", "status endpoint is meaningful while the job runs",
           status.status_code == 200 and "status" in status.json(),
           f"job status={status.json().get('status') if status.status_code == 200 else status.status_code}")


def probe_c4(c, token):
    """C4: a workspace/env region mismatch must fail the job, not strand it."""
    if not token:
        return
    headers = {"Authorization": f"Bearer {token}"}
    c.put("/api/workspace/config",
          json={"aws_region": "us-east-1", "aws_account_id": "123456789012"},
          headers=headers)

    r = c.post("/api/discovery/infrastructure", json={}, headers=headers)
    if r.status_code not in (200, 202):
        record("C4", "region mismatch does not 500 the request", False, f"status={r.status_code}")
        return
    record("C4", "region mismatch does not 500 the request", True, f"status={r.status_code}")

    job_id = r.json()["id"]
    deadline = time.monotonic() + 60
    job = None
    while time.monotonic() < deadline:
        job = c.get(f"/api/discovery/infrastructure/jobs/{job_id}", headers=headers).json()
        if job.get("status") in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.5)

    terminal = job.get("status") in ("completed", "failed")
    record("C4", "job reaches a terminal state instead of sitting in 'running'",
           terminal, f"status={job.get('status')}")
    if job.get("status") == "failed":
        record("C4", "failed job carries an error_message identifying the failure",
               bool(job.get("error_message")), str(job.get("error_message"))[:140])
    pending_steps = [s["step_name"] for s in job.get("steps", []) if s["status"] == "pending"]
    record("C4", "no step is left dangling in 'pending' after a terminal job",
           not pending_steps or job.get("status") == "completed",
           f"pending={pending_steps}")


def probe_m10(c):
    """M10: repeated failures lock the account, indistinguishably."""
    for _ in range(6):
        c.post("/api/auth/login", json={"username": USERNAME, "password": "wrong-password"})
    locked = c.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    unknown = c.post("/api/auth/login", json={"username": "nobody_here", "password": "x"})
    record("M10", "correct password rejected once the account is locked",
           locked.status_code == 401, f"status={locked.status_code}")
    record("M10", "locked response is indistinguishable from an unknown user",
           locked.json().get("detail") == unknown.json().get("detail"),
           f"{locked.json().get('detail')!r} vs {unknown.json().get('detail')!r}")


def probe_c3():
    """C3: the reviewer's seven-row leak table must fully redact."""
    sys.path.insert(0, str(BACKEND))
    from app.services.ssm_executor import redact_secrets

    rows = [
        ("define('DB_PASSWORD', 'Sup3rS3cret');", "Sup3rS3cret"),
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def", "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def"),
        ("Set-Cookie: wordpress_logged_in_abc=admin%7C1234%7Cdeadbeef; path=/", "admin%7C1234%7Cdeadbeef"),
        ("mysql://wpuser:Sup3rS3cret@prod-db.abc.us-west-2.rds.amazonaws.com:3306/wp", "Sup3rS3cret"),
        ("mysql -uwp -pSup3rS3cret wordpress_db", "Sup3rS3cret"),
        ("MYSQL_PWD=Sup3rS3cret mysqldump wordpress", "Sup3rS3cret"),
        ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"),
    ]
    leaked = []
    for line, secret in rows:
        if secret in redact_secrets(line):
            leaked.append(line[:48])
    record("C3", "all 7 rows of the reviewer's leak table redact",
           not leaked, f"leaked: {leaked}")


if __name__ == "__main__":
    main()
