"""Closed-loop core: fetch -> analyse -> concrete set-level diff proposals,
and apply the user-approved subset as ONE new routine (never overwrite).

State lives in app/state/ (proposals.json, applied.json) for the UI + webhook.
All numbers come from the deterministic engine/sessions — no free-text math.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import seed_run as sr  # noqa: E402
from plateau_engine import analyse_all, sessions_for  # noqa: E402

STATE_DIR = HERE / "state"
STATE_DIR.mkdir(exist_ok=True)


def _snap(w: float) -> float:
    return round(w / 2.5) * 2.5


def _fetch_workouts() -> list[dict]:
    out, page = [], 1
    while True:
        d = sr._req("GET", f"/workouts?page={page}&pageSize=10")
        ws = d.get("workouts") or []
        out.extend(ws)
        if len(ws) < 10:
            return out
        page += 1


def _template_ids(workouts: list[dict]) -> dict[str, str]:
    ids = {}
    for w in workouts:
        for ex in w.get("exercises", []):
            if ex.get("title") and ex.get("exercise_template_id"):
                ids[ex["title"]] = ex["exercise_template_id"]
    return ids


def _last_session_sets(workouts: list[dict], title: str) -> list[dict]:
    for w in sorted(workouts, key=lambda x: x["start_time"], reverse=True):
        for ex in w.get("exercises", []):
            if ex["title"] == title:
                return [s for s in ex["sets"] if s.get("type") != "warmup"
                        and s.get("weight_kg") and s.get("reps")]
    return []


def build_proposals(workouts: list[dict]) -> list[dict]:
    ids = _template_ids(workouts)
    proposals = []
    for v in analyse_all(workouts):
        sessions = sessions_for(workouts, v.exercise)
        sets = _last_session_sets(workouts, v.exercise)
        prop = {"exercise": v.exercise, "template_id": ids.get(v.exercise),
                "status": v.status, "evidence": v.evidence,
                "suggestion": v.suggested_diff, "actionable": False,
                "change_summary": "No change proposed.", "sets_after": None}
        if sets and v.status in ("PLATEAU", "FATIGUE", "PROGRESSING"):
            top = max(sets, key=lambda s: s["weight_kg"])
            backoffs = [s for s in sets if s is not top]
            bo_w = backoffs[0]["weight_kg"] if backoffs else _snap(top["weight_kg"] * 0.85)
            bo_reps = backoffs[0]["reps"] if backoffs else 8
            if v.status == "PLATEAU":
                new_top = _snap(top["weight_kg"] * 0.95)
                new_sets = [{"type": "normal", "weight_kg": new_top, "reps": 5}] + \
                           [{"type": "normal", "weight_kg": _snap(new_top * 0.85),
                             "reps": 8}] * (len(backoffs) + 1)
                summary = (f"Top set {top['weight_kg']}kg -> {new_top}kg x5; "
                           f"back-off sets {len(backoffs)} -> {len(backoffs) + 1} "
                           f"at {_snap(new_top * 0.85)}kg x8 (accumulation reset).")
            elif v.status == "FATIGUE":
                new_top = _snap(top["weight_kg"] * 0.90)
                keep = max(len(backoffs) - 1, 0)
                new_sets = [{"type": "normal", "weight_kg": new_top,
                             "reps": top["reps"]}] + \
                           [{"type": "normal", "weight_kg": bo_w, "reps": bo_reps}] * keep
                summary = (f"Deload: top set {top['weight_kg']}kg -> {new_top}kg; "
                           f"back-off sets {len(backoffs)} -> {keep} (volume cut).")
            else:  # PROGRESSING
                new_top = top["weight_kg"] + 2.5
                new_sets = [{"type": "normal", "weight_kg": new_top,
                             "reps": top["reps"]}] + \
                           [{"type": "normal", "weight_kg": bo_w, "reps": bo_reps}] * len(backoffs)
                summary = (f"Progressing: top set {top['weight_kg']}kg -> {new_top}kg, "
                           f"structure unchanged.")
            prop.update({"actionable": True, "change_summary": summary,
                         "sets_after": new_sets,
                         "sets_before": [{"weight_kg": s["weight_kg"], "reps": s["reps"]}
                                         for s in sets]})
        proposals.append(prop)
    return proposals


def refresh_state() -> list[dict]:
    workouts = _fetch_workouts()
    proposals = build_proposals(workouts)
    (STATE_DIR / "proposals.json").write_text(json.dumps(
        {"generated_at": datetime.now(timezone.utc).isoformat(),
         "proposals": proposals}, indent=1))
    return proposals


class RoutineLimitError(RuntimeError):
    """Free Hevy accounts are capped at 4 routines (API-verified 403)."""


def _apply(chosen: list[dict]) -> dict:
    # Pre-check the free-plan routine cap so the user gets a clear message
    # instead of a raw 403 (Hevy: "Free accounts are limited to 4 routines").
    try:
        routines, page = [], 1
        while True:
            d = sr._req("GET", f"/routines?page={page}&pageSize=10")
            rs = d.get("routines") or []
            routines.extend(rs)
            if len(rs) < 10:
                break
            page += 1
        info = sr._req("GET", "/user/info")
        profile = info.get("user") or info
        if not profile.get("is_pro") and len(routines) >= 4:
            raise RoutineLimitError(
                f"routine-limit-exceeded: {len(routines)} routines on a "
                "free account")
    except RoutineLimitError:
        raise
    except Exception:
        pass  # pre-check is best-effort; the POST result is authoritative
    exercises = []
    for p in chosen:
        sets = [{"type": s["type"], "weight_kg": s["weight_kg"], "reps": s["reps"],
                 "rep_range": None} for s in p["sets_after"]]
        exercises.append({"exercise_template_id": p["template_id"],
                          "superset_id": None, "rest_seconds": 180, "sets": sets})
    title = "Plateau Breaker — " + datetime.now(timezone.utc).strftime("%Y-%m-%d")
    created = sr._req("POST", "/routines",
                      {"routine": {"title": title, "folder_id": None,
                                   "exercises": exercises}})
    r = created.get("routine") or created
    if isinstance(r, list):
        r = r[0]
    rid = r.get("id")
    back = sr._req("GET", f"/routines/{rid}")
    rb = back.get("routine") or back
    if isinstance(rb, list):
        rb = rb[0]
    return {"applied": True, "routine_id": rid, "title": title,
            "exercises": [p["exercise"] for p in chosen],
            "verified_exercises": len(rb.get("exercises", [])),
            "verified_sets": [len(e.get("sets", [])) for e in rb.get("exercises", [])],
            "at": datetime.now(timezone.utc).isoformat()}


def apply_proposals(accepted: list[str]) -> dict:
    state = json.loads((STATE_DIR / "proposals.json").read_text())
    chosen = [p for p in state["proposals"]
              if p["exercise"] in accepted and p["actionable"] and p["sets_after"]]
    if not chosen:
        return {"applied": False, "reason": "nothing accepted/actionable"}
    record = _apply(chosen)
    (STATE_DIR / "applied.json").write_text(json.dumps(record, indent=1))
    return record


# --- Multi-user variants (explicit token pair, Firestore-backed state) ---

def proposals_for(tokens: dict, save_fn) -> list[dict]:
    with sr.use_tokens(tokens, save_fn):
        return build_proposals(_fetch_workouts())


def apply_for(tokens: dict, save_fn, proposals: list[dict],
              accepted: list[str]) -> dict:
    chosen = [p for p in proposals
              if p["exercise"] in accepted and p["actionable"] and p["sets_after"]]
    if not chosen:
        return {"applied": False, "reason": "nothing accepted/actionable"}
    with sr.use_tokens(tokens, save_fn):
        return _apply(chosen)


if __name__ == "__main__":
    props = refresh_state()
    for p in props:
        print(f"{p['exercise']}: {p['status']} | {p['change_summary']}")
