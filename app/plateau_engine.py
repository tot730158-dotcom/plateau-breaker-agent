"""Plateau Breaker — deterministic detection engine.

No LLM touches numbers. Every verdict carries the evidence that produced it,
so the UI can show reasoning instead of a chat answer.
Input shape mirrors Hevy GET /v1/workouts (verified fields in ../PLAN.md §1).
"""
from dataclasses import dataclass, field

MIN_SESSIONS = 5          # below this we refuse to advise
PLATEAU_WINDOW = 3        # consecutive top sets with no e1RM progress
PLATEAU_TOLERANCE = 0.01  # <=1% e1RM gain over the window counts as stuck
PLATEAU_RPE = 9.0
FATIGUE_VOLUME_DROP = 0.20
FATIGUE_RPE_RISE = 1.0


def e1rm(weight_kg: float, reps: int) -> float:
    """Epley estimated 1RM."""
    return weight_kg * (1 + reps / 30) if reps > 1 else float(weight_kg)


@dataclass
class Session:
    date: str
    top_e1rm: float
    top_weight_kg: float
    top_reps: int
    volume_kg: float
    max_rpe: float | None


@dataclass
class Verdict:
    exercise: str
    status: str  # PLATEAU | FATIGUE | PROGRESSING | INSUFFICIENT_DATA
    evidence: list[str] = field(default_factory=list)
    suggested_diff: list[str] = field(default_factory=list)  # proposal only; user approves before any write


def sessions_for(workouts: list[dict], exercise_title: str) -> list[Session]:
    out = []
    for w in sorted(workouts, key=lambda x: x["start_time"]):
        for ex in w.get("exercises", []):
            if ex["title"] != exercise_title:
                continue
            working = [s for s in ex["sets"] if s.get("type") != "warmup"
                       and s.get("weight_kg") and s.get("reps")]
            if not working:
                continue
            top = max(working, key=lambda s: e1rm(s["weight_kg"], s["reps"]))
            rpes = [s["rpe"] for s in working if s.get("rpe")]
            out.append(Session(
                date=w["start_time"][:10],
                top_e1rm=round(e1rm(top["weight_kg"], top["reps"]), 1),
                top_weight_kg=top["weight_kg"], top_reps=top["reps"],
                volume_kg=sum(s["weight_kg"] * s["reps"] for s in working),
                max_rpe=max(rpes) if rpes else None,
            ))
    return out


def analyse(exercise_title: str, sessions: list[Session]) -> Verdict:
    if len(sessions) < MIN_SESSIONS:
        need = MIN_SESSIONS - len(sessions)
        return Verdict(exercise_title, "INSUFFICIENT_DATA",
                       [f"Only {len(sessions)} session(s) logged.",
                        f"Need {need} more session(s) before any recommendation — no guessing."])

    last, prev = sessions[-2:], sessions[-4:-2]
    vol_now = sum(s.volume_kg for s in last) / len(last)
    vol_prev = sum(s.volume_kg for s in prev) / len(prev)
    rpe_now = [s.max_rpe for s in last if s.max_rpe]
    rpe_prev = [s.max_rpe for s in prev if s.max_rpe]
    if (vol_prev and vol_now <= vol_prev * (1 - FATIGUE_VOLUME_DROP)
            and rpe_now and rpe_prev
            and sum(rpe_now) / len(rpe_now) - sum(rpe_prev) / len(rpe_prev) >= FATIGUE_RPE_RISE):
        return Verdict(exercise_title, "FATIGUE",
                       [f"Volume {vol_prev:.0f} -> {vol_now:.0f} kg ({(vol_now/vol_prev-1)*100:.0f}%).",
                        f"RPE {sum(rpe_prev)/len(rpe_prev):.1f} -> {sum(rpe_now)/len(rpe_now):.1f}."],
                       ["Deload week: -20% load, keep reps, then re-test."])

    window = sessions[-PLATEAU_WINDOW:]
    gain = window[-1].top_e1rm / window[0].top_e1rm - 1
    hard = all((s.max_rpe or 0) >= PLATEAU_RPE for s in window)
    if gain <= PLATEAU_TOLERANCE and hard:
        top = window[-1]
        return Verdict(exercise_title, "PLATEAU",
                       [f"Top-set e1RM flat over {PLATEAU_WINDOW} sessions: "
                        + " -> ".join(f"{s.top_e1rm}kg" for s in window) + ".",
                        f"Stuck at {top.top_weight_kg}kg x {top.top_reps}, RPE >= {PLATEAU_RPE:.0f} each time."],
                       [f"Back-off sets at {round(top.top_weight_kg * 0.9 / 2.5) * 2.5}kg for volume, "
                        "keep one top set; or swap variation for 3 weeks."])

    first, last_s = sessions[0], sessions[-1]
    return Verdict(exercise_title, "PROGRESSING",
                   [f"e1RM {first.top_e1rm}kg -> {last_s.top_e1rm}kg over {len(sessions)} sessions."],
                   ["Keep current progression; no change proposed."])


def analyse_all(workouts: list[dict]) -> list[Verdict]:
    titles = sorted({ex["title"] for w in workouts for ex in w.get("exercises", [])})
    return [analyse(t, sessions_for(workouts, t)) for t in titles]
