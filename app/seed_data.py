"""Seed workouts matching ../SEED_DATA.md. Template IDs are placeholders:
resolve real IDs via GET /v1/exercise_templates before any POST, and POST
one workout then GET it back before sending the rest (no DELETE exists).
"""
from datetime import date, timedelta

# (exercise, [(top_weight_kg, top_reps, rpe) per week x8]) — one top set + 2 back-off sets
SCRIPT = {
    "Bench Press":        [(60, 8, 8.0), (62.5, 8, 8.5), (65, 8, 9.0), (65, 8, 9.0),
                           (65, 8, 9.5), (65, 7, 9.5), (65, 8, 10.0), (65, 7, 10.0)],   # PLATEAU
    "Barbell Squat":      [(40, 8, 7.0), (50, 8, 7.5), (57.5, 8, 8.0), (65, 8, 8.0),
                           (70, 8, 8.5), (75, 7, 8.5), (77.5, 7, 8.5), (80, 6, 8.5)],  # PROGRESSING
    "Deadlift":           [(100, 6, 8.0), (110, 6, 8.0), (120, 5, 8.5), (130, 5, 8.5),
                           (140, 5, 9.0), (145, 4, 9.0), (145, 3, 10.0), (140, 3, 10.0)],  # FATIGUE
    "Overhead Press":     [(30, 8, 8.0), (32.5, 8, 8.5)],                              # INSUFFICIENT_DATA
}


def build_workouts(template_ids: dict[str, str], today: date | None = None) -> list[dict]:
    """8 weekly workouts (all lifts same day for seed simplicity; OHP weeks 1-2 only)."""
    today = today or date.today()
    workouts = []
    for week in range(8):
        day = today - timedelta(days=(7 - week) * 7)
        exercises = []
        for title, weeks in SCRIPT.items():
            if week >= len(weeks):
                continue
            weight, reps, rpe = weeks[week]
            fatigue = title == "Deadlift" and week >= 6
            backoff_sets = 1 if fatigue else 2  # volume drop drives the FATIGUE flag
            sets = [{"type": "normal", "weight_kg": weight, "reps": reps, "rpe": rpe}]
            # Hevy API accepts only RPE in {6, 7, 7.5, 8, 8.5, 9, 9.5, 10} (no 6.5);
            # snap the back-off RPE down to the largest valid value <= rpe - 1.
            _valid = [6.0, 7.0, 7.5, 8.0, 8.5, 9.0, 9.5, 10.0]
            _target = max(rpe - 1, 6.0)
            backoff_rpe = max(v for v in _valid if v <= _target)
            sets += [{"type": "normal", "weight_kg": round(weight * 0.85 / 2.5) * 2.5,
                      "reps": reps, "rpe": backoff_rpe}] * backoff_sets
            exercises.append({"title": title,
                              "exercise_template_id": template_ids.get(title, f"TODO-{title}"),
                              "sets": sets})
        workouts.append({"title": f"Seed week {week + 1}",
                         "start_time": f"{day.isoformat()}T18:00:00Z",
                         "end_time": f"{day.isoformat()}T19:00:00Z",
                         "exercises": exercises})
    return workouts
