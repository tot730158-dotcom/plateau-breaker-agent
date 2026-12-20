"""Firestore store for connected product users (multi-user OAuth flow).

Collections (default database):
  users/<hevy_user_id>      {tokens_json, username}
  sessions/<session_id>     {user_id}
  proposals/<hevy_user_id>  {proposals_json, generated_at}
Uses the same metadata-token + REST approach as token_store; no SDK.
"""
import json
import secrets
import urllib.request

import token_store


def _url(collection: str, doc_id: str) -> str:
    return (f"https://firestore.googleapis.com/v1/projects/{token_store._project()}"
            f"/databases/(default)/documents/{collection}/{doc_id}")


def _get(collection: str, doc_id: str):
    req = urllib.request.Request(_url(collection, doc_id))
    req.add_header("Authorization", "Bearer " + token_store._access_token())
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except Exception:
        return None


def _put(collection: str, doc_id: str, fields: dict) -> None:
    mask = "&".join(f"updateMask.fieldPaths={k}" for k in fields)
    body = json.dumps({"fields": {k: {"stringValue": v}
                                  for k, v in fields.items()}}).encode()
    req = urllib.request.Request(_url(collection, doc_id) + "?" + mask,
                                 data=body, method="PATCH")
    req.add_header("Authorization", "Bearer " + token_store._access_token())
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=15) as r:
        r.read()


def _field(doc, name):
    if not doc:
        return None
    return doc.get("fields", {}).get(name, {}).get("stringValue")


def save_user(tokens: dict) -> str:
    uid = tokens["user_id"]
    _put("users", uid, {"tokens_json": json.dumps(tokens),
                        "username": tokens.get("username", "")})
    return uid


def load_user(uid: str):
    raw = _field(_get("users", uid), "tokens_json")
    return json.loads(raw) if raw else None


def user_save_fn(uid: str):
    def _save(tokens: dict) -> None:
        _put("users", uid, {"tokens_json": json.dumps(tokens),
                            "username": tokens.get("username", "")})
    return _save


def create_session(uid: str) -> str:
    sid = secrets.token_hex(24)
    _put("sessions", sid, {"user_id": uid})
    return sid


def session_user(sid: str):
    if not sid:
        return None
    return _field(_get("sessions", sid), "user_id")


def save_proposals(uid: str, proposals: list, generated_at: str) -> None:
    _put("proposals", uid, {"proposals_json": json.dumps(proposals),
                            "generated_at": generated_at})


def load_proposals(uid: str):
    doc = _get("proposals", uid)
    raw = _field(doc, "proposals_json")
    if not raw:
        return None
    return {"proposals": json.loads(raw),
            "generated_at": _field(doc, "generated_at")}
