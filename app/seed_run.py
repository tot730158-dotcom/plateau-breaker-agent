"""Seed runner: POST seed workouts to the plateaubreaker_dev test account.

Usage:
  python3 seed_run.py --one    # POST week 1 only, GET it back, verify
  python3 seed_run.py --rest   # POST weeks 2-8, then report total count
Tokens are read from .tokens.json; on 401 the refresh token is used once
(refresh tokens rotate — the new pair is saved back, chmod 600).
Nothing secret is ever printed.
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from seed_data import build_workouts  # noqa: E402

TOKEN_PATH = HERE / ".tokens.json"
ENV_PATH = HERE / ".env.local"
API = "https://api.hevyapp.com/v1"
TOKEN_URL = "https://hevy.com/api/token"
CLIENT_ID = "3641e253336ab95abceaedd5f4160bb6"
TEMPLATE_IDS = {
    "Bench Press": "79D0BB3A",       # Bench Press (Barbell)
    "Barbell Squat": "D04AC939",      # Squat (Barbell)
    "Deadlift": "C6272009",           # Deadlift (Barbell)
    "Overhead Press": "7B8D84E8",     # Overhead Press (Barbell)
}


def _env_secret() -> str:
    import os
    if os.environ.get("HEVY_CLIENT_SECRET"):
        return os.environ["HEVY_CLIENT_SECRET"].strip()
    for line in ENV_PATH.read_text().splitlines():
        if line.startswith("HEVY_CLIENT_SECRET="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("secret missing")


def _tokens() -> dict:
    import os
    import token_store
    if _ACTIVE["tokens"] is not None:
        return _ACTIVE["tokens"]
    if token_store.enabled():
        stored = token_store.load_tokens()
        if stored:
            return stored
    if TOKEN_PATH.exists():
        return json.loads(TOKEN_PATH.read_text())
    if os.environ.get("HEVY_TOKENS_JSON"):
        seed = json.loads(os.environ["HEVY_TOKENS_JSON"])
        _save_tokens(seed)  # migrate the seed into the durable store
        return seed
    raise RuntimeError("tokens missing")


def _save_tokens(t: dict) -> None:
    import token_store
    if _ACTIVE["save"] is not None:
        _ACTIVE["tokens"] = t
        _ACTIVE["save"](t)
        return
    try:
        TOKEN_PATH.write_text(json.dumps(t))
        TOKEN_PATH.chmod(0o600)
    except OSError as e:
        print(f"local token write failed: {e}", flush=True)
    if token_store.enabled():
        try:
            token_store.save_tokens(t)
        except Exception as e:
            # A failed durable save after a rotation loses the pair —
            # make it loud in the platform logs.
            print(f"ERROR firestore token save failed: {e}", flush=True)
            raise


# --- Per-user token context (multi-user product flow) -------------------
# When active, _tokens/_save_tokens use the supplied pair + save callback
# instead of the dev account's store. Callers serialize with their own lock.
import contextlib  # noqa: E402

_ACTIVE = {"tokens": None, "save": None}


@contextlib.contextmanager
def use_tokens(tokens: dict, save_fn):
    _ACTIVE["tokens"] = tokens
    _ACTIVE["save"] = save_fn
    try:
        yield
    finally:
        _ACTIVE["tokens"] = None
        _ACTIVE["save"] = None


def _refresh() -> dict:
    t = _tokens()
    body = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": t["refresh_token"],
        "client_id": CLIENT_ID,
        "client_secret": _env_secret(),
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=body)
    with urllib.request.urlopen(req, timeout=25) as r:
        new = json.load(r)
    # Refresh responses omit username/profile_pic; keep old values.
    for k in ("username", "profile_pic", "user_id"):
        if k not in new and k in t:
            new[k] = t[k]
    _save_tokens(new)
    return new


def _req(method: str, path: str, payload: dict | None = None, retry: bool = True):
    t = _tokens()
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + t["access_token"])
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401 and retry:
            _refresh()
            return _req(method, path, payload, retry=False)
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"{method} {path} HTTP {e.code}: {detail}") from None


def _payload(w: dict) -> dict:
    exercises = []
    for ex in w["exercises"]:
        sets = []
        for s in ex["sets"]:
            sets.append({"type": s["type"], "weight_kg": s["weight_kg"],
                         "reps": s["reps"], "rpe": s["rpe"]})
        exercises.append({"exercise_template_id": ex["exercise_template_id"],
                          "superset_id": None, "sets": sets})
    return {"workout": {"title": w["title"], "description": "Plateau Breaker seed data",
                        "start_time": w["start_time"], "end_time": w["end_time"],
                        "exercises": exercises}}


def _created_id(created):
    w = created.get("workout")
    if isinstance(w, list) and w:
        return w[0].get("id")
    if isinstance(w, dict):
        return w.get("id")
    return created.get("id")


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    workouts = build_workouts(TEMPLATE_IDS)
    if mode == "--one":
        created = _req("POST", "/workouts", _payload(workouts[0]))
        wid = _created_id(created)
        print("POST week1 -> id:", wid)
        back = _req("GET", f"/workouts/{wid}")
        w = back.get("workout") or back
        exs = w.get("exercises", [])
        print("GET back: title=", w.get("title"), "| exercises=", len(exs),
              "| sets per exercise=", [len(e.get("sets", [])) for e in exs])
        print("count now:", _req("GET", "/workouts/count"))
    elif mode == "--rest":
        ids = []
        for w in workouts[1:]:
            created = _req("POST", "/workouts", _payload(w))
            ids.append(_created_id(created))
        print("POST weeks 2-8 ->", len(ids), "workouts")
        print("count now:", _req("GET", "/workouts/count"))
    else:
        raise SystemExit("usage: seed_run.py --one | --rest")


if __name__ == "__main__":
    main()
