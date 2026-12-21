#!/usr/bin/env python3
"""C4 network API, the rules without HTTP: tokens, roles, the approval check and the audit log (curveball, ADR-012).

Used by c4/api.py (the server) and c4/tests/test_api_rules.py. Every function takes the time as an argument (now, Unix
seconds), so the tests can move the clock. DaoPhang's decisions (2026-12-18) behind each rule are in ADR-012.

Settings: the running API reads c4/build/api/settings.json (constants.API_SETTINGS_LIVE) on every request. APPLY
installs it from RENDER's c4/build/api-settings.json, which comes from the intent's api container (token-lifetime,
client list, revoked-token). No settings file, or one that is not valid JSON: no client, so no login works (closed).

Tokens:
    - A client logs in with its name and secret. The secret is read from the API's environment, from the variable the
      intent names (client/secret-env); the values come from c4/.env on the host, never from Git. A secret shorter
      than constants.API_MIN_SECRET_LENGTH, or "change-me", disables that client.
    - A token is "<token ID>.<secret part>": the ID is 12 random hex characters (the YANG typedef token-id), the
      secret part 32 random bytes (URL-safe base64). The store (c4/build/api/tokens.json) keeps only the ID, the
      SHA-256 of the secret part, the client, the role and the times. The audit log records the ID, never the token.
    - A token is refused (401) when: it is malformed or unknown, its secret part is wrong, its ID is in the intent's
      revoked-token, its client is no longer in the intent, or it is past its expiry. The expiry is the earlier of
      "issued + token-lifetime when issued" and "issued + token-lifetime now", so lowering token-lifetime in the
      intent also shortens tokens already issued.
    - The role is taken from the intent at each request (a client moved from netops to viewer loses apply at once).
      What each role may run: constants.API_ROLE_STAGES (403 otherwise).

Approval (DaoPhang 2026-12-18: the API applies only the committed intent): "bash c4/pipeline.sh approve" runs git on
the host and copies every file of c1/intent and c1/yang at HEAD into c4/build/approved/<commit>/, with their SHA-256
in c4/build/approved/approved.json. check_approval() lets a stage run with COMMIT=<that commit> and INTENT_CLEAN=yes
only if the files on disk are exactly those files (same list, same hashes, and the copies still match). A stolen
netops token therefore cannot apply anything a member did not commit and approve.
"""
import datetime
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading

import constants as K

WEAK_SECRETS = ("change-me",)
EMPTY_SETTINGS = {"token-lifetime": None, "client": [], "revoked-token": []}


class Refused(Exception):
    """A request the API turns down. status: HTTP status. public: the message the caller sees (it never says which
    of "unknown client" and "wrong secret" it was). detail: the full reason, for the audit log only."""

    def __init__(self, status, public, detail=None, token_id=None, client=None, role=None):
        super().__init__(detail or public)
        self.status, self.public, self.detail = status, public, detail or public
        self.token_id, self.client, self.role = token_id, client, role


def iso(now):
    """Unix seconds -> "2026-12-18T09:00:00Z" (UTC)."""
    return datetime.datetime.fromtimestamp(int(now), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    with open(path, "rb") as f:
        return sha256_bytes(f.read())


# --- settings ------------------------------------------------------------------------------------------------------

def load_settings(path):
    """(settings, sha256 of the file or None). A missing or broken file gives EMPTY_SETTINGS: no login works."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return dict(EMPTY_SETTINGS), None
    try:
        data = json.loads(raw.decode("utf-8"))
        settings = {"token-lifetime": data.get("token-lifetime"),
                    "client": list(data.get("client") or []),
                    "revoked-token": list(data.get("revoked-token") or [])}
    except (ValueError, AttributeError):
        settings = dict(EMPTY_SETTINGS)
    return settings, sha256_bytes(raw)


def find_client(settings, name):
    for c in settings["client"]:
        if c.get("name") == name:
            return c
    return None


def client_secret(client, environ):
    """The client's secret from the environment, or None when the client is disabled (not set, too short, weak)."""
    value = environ.get(client.get("secret-env", ""), "")
    if len(value) < K.API_MIN_SECRET_LENGTH or value in WEAK_SECRETS:
        return None
    return value


def enabled_clients(settings, environ):
    return [c["name"] for c in settings["client"] if client_secret(c, environ) is not None]


# --- tokens --------------------------------------------------------------------------------------------------------

class TokenStore:
    """c4/build/api/tokens.json: {token ID: {"sha256", "client", "role", "issued", "expires"}}. Hashes only.
    Records stay a day after they expire, so a late request with an old token is logged as "expired", not "unknown"."""

    KEEP_EXPIRED_SECONDS = 86400

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}

    def _save(self, data):
        folder = os.path.dirname(self.path) or "."
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tokens.")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def add(self, token_id, record, now):
        with self.lock:
            data = {k: v for k, v in self._load().items() if v.get("expires", 0) + self.KEEP_EXPIRED_SECONDS > now}
            data[token_id] = record
            self._save(data)

    def get(self, token_id):
        with self.lock:
            return self._load().get(token_id)


def new_token(rng=secrets):
    """(token ID, secret part). rng is replaceable in tests; it needs token_hex and token_urlsafe."""
    return rng.token_hex(K.API_TOKEN_ID_HEX // 2), rng.token_urlsafe(32)


def login(settings, environ, client_name, secret, now, store, rng=secrets):
    """Issue a token. Returns what the caller gets back; raises Refused(401) for a bad client or secret."""
    generic = "unknown client or wrong secret"
    client = find_client(settings, client_name) if isinstance(client_name, str) else None
    if client is None:
        raise Refused(401, generic, f"login refused: no client {client_name!r} in the intent", client=client_name)
    expected = client_secret(client, environ)
    if expected is None:
        raise Refused(401, generic, f"login refused: client {client_name} is disabled (its secret "
                      f"{client['secret-env']} is not set, shorter than {K.API_MIN_SECRET_LENGTH} or weak)",
                      client=client_name, role=client["role"])
    if not isinstance(secret, str) or not hmac.compare_digest(secret.encode(), expected.encode()):
        raise Refused(401, generic, f"login refused: wrong secret for client {client_name}",
                      client=client_name, role=client["role"])
    lifetime = settings.get("token-lifetime")
    if not isinstance(lifetime, int) or lifetime <= 0:
        raise Refused(503, "the API has no token-lifetime setting", "login refused: no token-lifetime in the settings",
                      client=client_name, role=client["role"])
    token_id, part = new_token(rng)
    issued, expires = int(now), int(now) + lifetime
    store.add(token_id, {"sha256": sha256_bytes(part.encode()), "client": client_name, "role": client["role"],
                         "issued": issued, "expires": expires}, now)
    return {"token": f"{token_id}.{part}", "token_id": token_id, "client": client_name, "role": client["role"],
            "issued_at": iso(issued), "expires_at": iso(expires), "expires_in": lifetime}


def authenticate(settings, authorization, now, store):
    """Check an "Authorization: Bearer <token>" value. Returns {"token_id", "client", "role"}; raises Refused(401)."""
    if not authorization or not authorization.startswith("Bearer "):
        raise Refused(401, "a bearer token is required", "no bearer token")
    token = authorization[len("Bearer "):].strip()
    token_id, dot, part = token.partition(".")
    if not dot or len(token_id) != K.API_TOKEN_ID_HEX or any(ch not in "0123456789abcdef" for ch in token_id):
        raise Refused(401, "invalid token", "malformed token")
    record = store.get(token_id)
    if record is None:
        raise Refused(401, "invalid token", "unknown token ID", token_id=token_id)
    who = {"token_id": token_id, "client": record.get("client"), "role": record.get("role")}
    if not hmac.compare_digest(sha256_bytes(part.encode()), record.get("sha256", "")):
        raise Refused(401, "invalid token", "wrong secret part for this token ID", **who)
    if token_id in settings["revoked-token"]:
        raise Refused(401, "token revoked", "token revoked (its ID is in the intent's api/revoked-token)", **who)
    client = find_client(settings, record.get("client"))
    if client is None:
        raise Refused(401, "invalid token", f"client {record.get('client')} is no longer in the intent", **who)
    lifetime = settings.get("token-lifetime")
    deadline = record["expires"]
    if isinstance(lifetime, int):
        deadline = min(deadline, record["issued"] + lifetime)
    if now >= deadline:
        raise Refused(401, "token expired", f"token expired at {iso(deadline)}", **who)
    return {"token_id": token_id, "client": client["name"], "role": client["role"]}


def authorize(who, stage):
    """Raise Refused(403) unless the token's role may run this stage."""
    if stage not in K.API_ROLE_STAGES.get(who["role"], ()):
        raise Refused(403, f"role {who['role']} may not run {stage}",
                      f"role {who['role']} may not run {stage}", **who)


# --- approval ------------------------------------------------------------------------------------------------------

def files_under(repo, folders):
    """Every file under the folders (paths relative to repo, "/" separators), sorted."""
    out = []
    for folder in folders:
        for root, dirs, files in os.walk(os.path.join(repo, folder)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                out.append(os.path.relpath(os.path.join(root, name), repo).replace(os.sep, "/"))
    return sorted(out)


def check_approval(repo, manifest_path=None):
    """(commit, None) when the intent and YANG on disk are exactly the approved commit's; else (None, reason)."""
    manifest_path = manifest_path or os.path.join(repo, K.API_APPROVED_MANIFEST)
    try:
        with open(manifest_path, encoding="utf-8") as f:
            manifest = json.load(f)
        commit, files = manifest["commit"], manifest["files"]
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None, "no approved intent: run bash c4/pipeline.sh approve on the host (it needs a committed intent)"
    on_disk = files_under(repo, K.API_APPROVED_PATHS)
    if on_disk != sorted(files):
        extra = sorted(set(on_disk) - set(files))
        missing = sorted(set(files) - set(on_disk))
        return None, (f"the files on disk are not the ones approved at {commit} (extra: {extra or 'none'}, "
                      f"missing: {missing or 'none'}): commit, then run bash c4/pipeline.sh approve")
    copies = os.path.join(os.path.dirname(manifest_path), commit)
    for path, digest in sorted(files.items()):
        if sha256_file(os.path.join(repo, path)) != digest:
            return None, f"{path} has changed since it was approved at {commit}: commit, then run bash c4/pipeline.sh approve"
        copy = os.path.join(copies, path)
        if not os.path.isfile(copy) or sha256_file(copy) != digest:
            return None, f"the approved copy of {path} is missing or changed: run bash c4/pipeline.sh approve again"
    return commit, None


# --- audit log -----------------------------------------------------------------------------------------------------

def audit_record(now, method, path, status, token_id=None, client=None, role=None, detail="", stage_exit=None,
                 commit=None):
    """One audit line as a dict. It never holds a token or a secret, only the token ID."""
    return {"time": iso(now), "method": method, "path": path, "status": status, "token_id": token_id or "-",
            "client": client or "-", "role": role or "-", "stage_exit": stage_exit, "commit": commit,
            "detail": detail}


class AuditLog:
    """c4/build/api/audit.log: one JSON object per line, appended and flushed to disk at each request."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def write(self, record):
        line = json.dumps(record, sort_keys=True) + "\n"
        with self.lock:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
