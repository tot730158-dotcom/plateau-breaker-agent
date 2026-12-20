"""Offline acceptance test: seed script must produce exactly the 4 scripted verdicts."""
from plateau_engine import analyse_all
from seed_data import build_workouts

EXPECTED = {"Bench Press": "PLATEAU", "Barbell Squat": "PROGRESSING",
            "Deadlift": "FATIGUE", "Overhead Press": "INSUFFICIENT_DATA"}

if __name__ == "__main__":
    verdicts = {v.exercise: v for v in analyse_all(build_workouts({}))}
    for title, want in EXPECTED.items():
        got = verdicts[title]
        print(f"{title}: {got.status} (want {want}) — {' | '.join(got.evidence)}")
        assert got.status == want, f"{title}: got {got.status}, want {want}"
    print("PASS 4/4")
