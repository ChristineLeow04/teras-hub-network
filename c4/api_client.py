#!/usr/bin/env python3
"""Client for the C4 network API (curveball, ADR-012). Runs inside teras-c4 (the API listens on 127.0.0.1 there).
From the host, use bash c4/api.sh, which runs this through docker exec with the secrets from c4/.env.

    python3 c4/api_client.py health
    python3 c4/api_client.py login CLIENT [--save FILE]
        log in; the secret is read from the variable the intent names for CLIENT (c4/build/api/settings.json,
        client/secret-env). Prints the answer (with the token); --save also writes the token to FILE (mode 600)
    python3 c4/api_client.py call STAGE (--login CLIENT | --token TOKEN | --token-file FILE)
        STAGE: plan, verify, drift (GET) or apply (POST). Prints the HTTP status, then the stage's output

Exit codes: 0 = HTTP 200 and the stage (if any) exited 0; 3 = HTTP 200 and the stage exited 3 (changes pending, drift
found, ...); 1 = refused (401, 403, 409, 4xx) or the stage failed; 2 = could not run (no API, 503, bad arguments).
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import api_auth as A                   # noqa: E402
import constants as K                  # noqa: E402

BASE = f"http://{K.API_HOST}:{K.API_PORT}/api/v1"
METHOD = {"plan": "GET", "verify": "GET", "drift": "GET", "apply": "POST"}


def request(method, path, body=None, token=None, timeout=K.API_STAGE_TIMEOUT_SECONDS + 30):
    """(HTTP status, JSON answer). Raises OSError when the API cannot be reached."""
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


def secret_for(client):
    settings, _ = A.load_settings(os.path.join(REPO, K.API_SETTINGS_LIVE))
    c = A.find_client(settings, client)
    if c is None:
        return None, f"no client {client!r} in the installed API settings ({K.API_SETTINGS_LIVE})"
    value = os.environ.get(c["secret-env"], "")
    if not value:
        return None, f"{c['secret-env']} is not set in this environment (bash c4/api.sh loads it from c4/.env)"
    return value, None


def do_login(client):
    secret, why = secret_for(client)
    if secret is None:
        print(f"API CLIENT ERROR: {why}")
        return None, 2
    status, answer = request("POST", "/auth/token", {"client": client, "secret": secret})
    if status != 200:
        print(f"HTTP {status} login {client}: {answer.get('error', answer)}")
        return None, 1 if status < 500 else 2
    print(f"HTTP 200 login {client}: token ID {answer['token_id']}, role {answer['role']}, "
          f"expires {answer['expires_at']} ({answer['expires_in']} s)")
    return answer, 0


def main(argv):
    parser = argparse.ArgumentParser(description="C4 network API client (inside teras-c4)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health")
    p_login = sub.add_parser("login")
    p_login.add_argument("client")
    p_login.add_argument("--save", metavar="FILE")
    p_call = sub.add_parser("call")
    p_call.add_argument("stage", choices=sorted(METHOD))
    who = p_call.add_mutually_exclusive_group(required=True)
    who.add_argument("--login", metavar="CLIENT")
    who.add_argument("--token")
    who.add_argument("--token-file", metavar="FILE")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "health":
            status, answer = request("GET", "/health", timeout=10)
            print(f"HTTP {status} health: {json.dumps(answer, sort_keys=True)}")
            return 0 if status == 200 else 1
        if args.cmd == "login":
            answer, rc = do_login(args.client)
            if answer is None:
                return rc
            if args.save:
                fd = os.open(args.save, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(answer["token"] + "\n")
                print(f"token saved to {args.save}")
            else:
                print(answer["token"])
            return 0
        # call
        if args.login:
            answer, rc = do_login(args.login)
            if answer is None:
                return rc
            token = answer["token"]
        elif args.token_file:
            with open(args.token_file) as f:
                token = f.read().strip()
        else:
            token = args.token
        status, answer = request(METHOD[args.stage], "/" + args.stage, token=token)
    except OSError as e:
        print(f"API CLIENT ERROR: cannot reach {BASE} ({e}); start it with: bash c4/api.sh start")
        return 2
    if "output" in answer:
        print(f"HTTP {status} {METHOD[args.stage]} /api/v1/{args.stage}: stage exit {answer['exit']}, "
              f"approved commit {answer.get('commit') or 'none'}")
        print(answer["output"].rstrip("\n"))
    else:
        print(f"HTTP {status} {METHOD[args.stage]} /api/v1/{args.stage}: {answer.get('error', answer)}")
    if status == 200:
        return 3 if answer.get("exit") == 3 else 0
    return 2 if status >= 500 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
