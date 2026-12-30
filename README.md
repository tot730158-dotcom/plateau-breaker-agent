# Plateau Breaker Agent

An agent that watches your Hevy training and breaks plateaus — with the
reasoning shown, and with you approving every change.

**Live app:** https://plateau-breaker-o7cdqk3gzq-uw.a.run.app/
**Competition:** Hevy Labs — Best AI & Agents

## The loop

1. **Analyse.** After you connect your Hevy account (OAuth), the agent
   reads your logged workouts and, for each exercise, computes the top-set
   estimated-1RM trend, training volume, and RPE drift across your recent
   sessions. Each exercise gets a verdict — `PROGRESSING`, `PLATEAU`,
   `FATIGUE`, or `INSUFFICIENT_DATA` — on an evidence card that shows the
   actual numbers behind the call. Too little history? It says so instead
   of guessing.
2. **Propose.** For plateaued or fatigued lifts it prepares an exact
   set-level diff for your next routine (deload-and-rebuild for a plateau,
   volume cut for fatigue, +2.5 kg when you are progressing). Nothing is
   written yet.
3. **Approve.** You tick the changes you accept — item by item — and press
   Apply. Only then does the agent write, and it only ever creates a
   **new** routine containing the accepted exercises. Existing routines
   are never edited or deleted. The created routine is read back from
   Hevy and verified before the result is shown.
4. **Re-check.** A Hevy webhook fires on every new workout; the agent
   re-runs the analysis automatically, so your review page is already
   current when you open it before the next session.

## Why this is an agent, not a report

- It acts on a trigger (new workout webhook), not on request.
- It shows its reasoning: every verdict carries the session numbers it
  was derived from, so a human can audit or overrule it.
- The human stays in control of every write to their account.
- It closes the loop: apply -> train -> webhook re-analysis -> new verdict.

## Data promises

- Your workout data is **never used to train AI models**.
- Your data is **never sold or shared** with third parties.
- It is a guardrailed hybrid agent: the measurement layer is deterministic
  (every number reproducible, zero hallucination), while the agent layer
  is event-driven and writes only what you approve.
- Disconnect at any time by revoking the app in Hevy; stored access
  tokens are deleted on disconnect.
- Note: Hevy caps free accounts at 4 routines. If you are at the cap,
  the app tells you to delete one routine first — nothing is written
  until there is a free slot.

## Trying it

1. Open the live app and choose **Connect your Hevy account**.
2. Approve the OAuth scopes (read profile/workouts/routines, write new
   routines).
3. Review your evidence cards, tick what you accept, press **Apply**.
4. Log a workout in Hevy and watch the verdicts refresh.

## Tech

Python 3.12 (standard library only) on Google Cloud Run; per-user OAuth
tokens in Firestore (refresh-token rotation survives scale-to-zero);
HMAC-SHA256-verified webhooks answered in under a second; the analysis
engine is deterministic and unit-tested (`app/test_engine.py`).

## Layout

- `app/plateau_engine.py` — progression analysis (e1RM trend, volume, RPE drift)
- `app/loop.py` — diff proposals + verified write-back
- `app/product.py` — landing, OAuth connect, per-user review/apply
- `app/server.py` — combined HTTP server (product + webhook + demo UI)
- `app/token_store.py`, `app/user_store.py` — Firestore persistence
- `app/webhook_receiver.py` — HMAC-verified webhook intake + re-analysis
