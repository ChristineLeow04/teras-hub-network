#!/usr/bin/env python3
"""C4 network API (curveball: leaked API token, ADR-012). Python standard library only; runs inside teras-c4.

Start it from the host with "bash c4/api.sh start" (it loads the client secrets from c4/.env). By hand, inside
teras-c4, from the repo root:
    python3 c4/api.py [--port N]

It listens on 127.0.0.1 only (constants.API_HOST/API_PORT): teras-c4 has no network (--network none, ADR-004), so
callers run inside the container (c4/api_client.py, or c4/api.sh from the host through docker exec).

Endpoints (docs/design.md section 11, with the roles DaoPhang chose; c4/api_auth.py has the rules):
    POST /api/v1/auth/token   body {"client": NAME, "secret": SECRET} -> a token valid for the intent's token-lifetime
    GET  /api/v1/plan         viewer, netops    sh c4/run.sh plan
    GET  /api/v1/verify       viewer, netops    sh c4/run.sh verify
    GET  /api/v1/drift        viewer, netops    sh c4/run.sh drift     (needs the approved intent, like the CLI)
    POST /api/v1/apply        netops            sh c4/run.sh apply     (needs the approved intent: never a file sent in
                                                                        the request; the body is ignored)
    GET  /api/v1/health       anyone            {"settings_sha256", "token_lifetime", "enabled_clients"}; VERIFY uses it
Every stage runs with COMMIT=<approved commit> and INTENT_CLEAN=yes only when c4/api_auth.check_approval() accepts the
files on disk; otherwise PLAN and VERIFY run with INTENT_CLEAN=no (they only print it) and APPLY and DRIFT are refused
here (409) before anything runs. The stage gets the API's environment without the client secrets.

Answers: 200 = the stage exited 0 (done, no changes) or 3 (changes pending / drift found / applied with unexpected
objects); 409 = the stage refused or failed (exit 1), or no approved intent; 503 = it could not run (exit 2, for example
the pipeline lock is busy; Retry-After: 10). 401 = no valid token; 403 = the role may not run that stage; 404, 405, 400.
Every request, including refused ones, is one line in c4/build/api/audit.log (token ID, client, role, status, stage
exit, commit, reason), never the token or a secret.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import api_auth as A                   # noqa: E402
import constants as K                  # noqa: E402

STAGES = {("GET", "/api/v1/plan"): "plan", ("GET", "/api/v1/verify"): "verify",
          ("GET", "/api/v1/drift"): "drift", ("POST", "/api/v1/apply"): "apply"}
NEEDS_APPROVAL = ("apply", "drift")
MAX_BODY = 4096
STATUS_FOR_EXIT = {0: 200, 3: 200, 1: 409, 2: 503}


def path_of(name):
    return os.path.join(REPO, name)


STORE = A.TokenStore(path_of(K.API_TOKENS))
AUDIT = A.AuditLog(path_of(K.API_AUDIT_LOG))


def stage_environment(settings, commit):
    """The API's environment without any client secret, plus what c4/pipeline.sh would pass."""
    secret_names = {c.get("secret-env") for c in settings["client"]}
    env = {k: v for k, v in os.environ.items() if k not in secret_names and not k.startswith("TERAS_API_")}
    env.update({"COMMIT": commit or "MISSING", "INTENT_CLEAN": "yes" if commit else "no",
                "INTENT": K.DEFAULT_INTENT})
    return env


def run_stage(stage, settings, commit):
    """Run one pipeline stage as c4/pipeline.sh would inside teras-c4. Returns (exit code, output)."""
    try:
        p = subprocess.run(["sh", "c4/run.sh", stage], cwd=REPO, env=stage_environment(settings, commit),
                           capture_output=True, text=True, timeout=K.API_STAGE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") if isinstance(e.stdout, str) else ""
        return 2, out + f"\nAPI: the stage ran longer than {K.API_STAGE_TIMEOUT_SECONDS} s and was stopped (exit 2)"
    rc = p.returncode if p.returncode in STATUS_FOR_EXIT else 2
    return rc, (p.stdout or "") + (p.stderr or "")


class Handler(BaseHTTPRequestHandler):
    server_version = "teras-c4-api/1"
    sys_version = ""

    def log_message(self, fmt, *args):          # the audit log records every request; no stderr noise
        pass

    # --- helpers ---
    def reply(self, status, body, headers=None):
        data = (json.dumps(body, indent=2, sort_keys=True) + "\n").encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def audit(self, status, **fields):
        AUDIT.write(A.audit_record(time.time(), self.command, self.path, status, **fields))

    def body_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise A.Refused(400, "request body too large", f"body of {length} bytes")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise A.Refused(400, "body must be JSON", "body is not JSON")
        if not isinstance(data, dict):
            raise A.Refused(400, "body must be a JSON object", "body is not a JSON object")
        return data

    # --- dispatch ---
    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def handle_request(self):
        settings, digest = A.load_settings(path_of(K.API_SETTINGS_LIVE))
        try:
            if self.path == "/api/v1/health" and self.command == "GET":
                self.audit(200, detail="health")
                self.reply(200, {"settings_sha256": digest, "token_lifetime": settings["token-lifetime"],
                                 "enabled_clients": A.enabled_clients(settings, os.environ)})
                return
            if self.path == "/api/v1/auth/token":
                if self.command != "POST":
                    raise A.Refused(405, "use POST", "wrong method for /api/v1/auth/token")
                body = self.body_json()
                issued = A.login(settings, os.environ, body.get("client"), body.get("secret"), time.time(), STORE)
                self.audit(200, token_id=issued["token_id"], client=issued["client"], role=issued["role"],
                           detail=f"token issued, expires {issued['expires_at']}")
                self.reply(200, issued)
                return
            stage = STAGES.get((self.command, self.path))
            if stage is None:
                known = {p for _, p in STAGES} | {"/api/v1/health", "/api/v1/auth/token"}
                if self.path in known:
                    raise A.Refused(405, "method not allowed", f"{self.command} not allowed on {self.path}")
                raise A.Refused(404, "not found", f"no endpoint {self.path}")
            who = A.authenticate(settings, self.headers.get("Authorization"), time.time(), STORE)
            A.authorize(who, stage)
            commit, reason = A.check_approval(REPO)
            if stage in NEEDS_APPROVAL and commit is None:
                raise A.Refused(409, reason, f"{stage} refused: {reason}", **who)
            rc, output = run_stage(stage, settings, commit)
            status = STATUS_FOR_EXIT[rc]
            self.audit(status, stage_exit=rc, commit=commit, detail=f"{stage} ran, exit {rc}", **who)
            headers = {"Retry-After": "10"} if status == 503 else None
            self.reply(status, {"stage": stage, "exit": rc, "commit": commit, "intent_clean": commit is not None,
                                "output": output}, headers)
        except A.Refused as r:
            self.audit(r.status, token_id=r.token_id, client=r.client, role=r.role, detail=r.detail)
            headers = {"WWW-Authenticate": "Bearer"} if r.status == 401 else None
            self.reply(r.status, {"error": r.public}, headers)


def main(argv):
    parser = argparse.ArgumentParser(description="C4 network API (inside teras-c4)")
    parser.add_argument("--port", type=int, default=K.API_PORT)
    args = parser.parse_args(argv)
    os.makedirs(path_of(K.API_DIR), exist_ok=True)
    server = ThreadingHTTPServer((K.API_HOST, args.port), Handler)
    settings, digest = A.load_settings(path_of(K.API_SETTINGS_LIVE))
    print(f"{A.iso(time.time())} API listening on http://{K.API_HOST}:{args.port} (settings sha256 {digest}, "
          f"enabled clients: {', '.join(A.enabled_clients(settings, os.environ)) or 'none'})", flush=True)
    AUDIT.write(A.audit_record(time.time(), "-", "-", 0, detail=f"API started on port {args.port}"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
