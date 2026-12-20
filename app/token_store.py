"""Firestore-backed token store for Cloud Run (no extra dependencies).

Hevy refresh tokens rotate on every use, so the pair must live somewhere
durable — the container filesystem is ephemeral. Firestore's free tier
covers this easily (single document, overwritten in place; no version
accumulation like Secret Manager).

Enabled only when TOKENS_STORE=firestore. Uses the instance metadata
server for an access token and the Firestore REST API.
Docs: hevy/tokens {tokens_json}, hevy/status {status_json}.
"""
import json
import os
import time
import urllib.request

_META = "http://metadata.google.internal/computeMetadata/v1"
_FS = "https://firestore.googleapis.com/v1"
_cache = {"token": None, "exp": 0.0}


def enabled() -> bool:
    return os.environ.get("TOKENS_STORE") == "firestore"


def _metadata(path: str) -> str:
    req = urllib.request.Request(_META + path, headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode()


def _project() -> str:
    return os.environ.get("GOOGLE_CLOUD_PROJECT") or _metadata("/project/project-id")


def _access_token() -> str:
    now = time.time()
    if _cache["token"] and now < _cache["exp"] - 60:
        return _cache["token"]
    req = urllib.request.Request(
        _META + "/instance/service-accounts/default/token",
        headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.load(r)
    _cache["token"] = data["access_token"]
    _cache["exp"] = now + int(data.get("expires_in", 3600))
    return _cache["token"]


def _doc_url(name: str) -> str:
    return (f"{_FS}/projects/{_project()}/databases/(default)"
            f"/documents/hevy/{name}")


def _get_doc(name: str):
    req = urllib.request.Request(_doc_url(name))
    req.add_header("Authorization", "Bearer " + _access_token())
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except Exception:
        return None


def _put_field(name: str, field: str, value: str) -> None:
    url = _doc_url(name) + f"?updateMask.fieldPaths={field}"
    body = json.dumps({"fields": {field: {"stringValue": value}}}).encode()
    req = urllib.request.Request(url, data=body, method="PATCH")
    req.add_header("Authorization", "Bearer " + _access_token())
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=15) as r:
        r.read()


def load_tokens():
    doc = _get_doc("tokens")
    if not doc:
        return None
    raw = doc.get("fields", {}).get("tokens_json", {}).get("stringValue")
    return json.loads(raw) if raw else None


def save_tokens(tokens: dict) -> None:
    _put_field("tokens", "tokens_json", json.dumps(tokens))


def save_status(status: dict) -> None:
    try:
        _put_field("status", "status_json", json.dumps(status))
    except Exception as e:  # never let status writes break a request
        print(f"status save failed: {e}", flush=True)


def load_status():
    doc = _get_doc("status")
    if not doc:
        return None
    raw = doc.get("fields", {}).get("status_json", {}).get("stringValue")
    return json.loads(raw) if raw else None
