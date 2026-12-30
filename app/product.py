"""Multi-user product flow: landing page, Hevy OAuth connect, and a
per-user review page (evidence cards + per-item approval + write-back).

The dev-account admin UI (ui.py) is untouched; this module serves the
public product surface:
  GET  /                landing page with a Connect button
  GET  /oauth/start     redirect to Hevy authorize (state cookie set)
  GET  /oauth/callback  exchange code, store user tokens in Firestore,
                        set a session cookie, redirect to /me
  GET  /me              the signed-in user's own analysis (?refresh=1)
  POST /me/apply        write ONE new routine with the accepted diffs
Tokens are stored per user in Firestore (user_store); every Hevy call for
a user runs under one lock with that user's token pair (seed_run context).
"""
import html
import json
import os
import secrets
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import loop
import seed_run as sr
import ui as ui_mod
import user_store

CLIENT_ID = "3641e253336ab95abceaedd5f4160bb6"
AUTHORIZE_URL = "https://hevy.com/oauth/authorize"
TOKEN_URL = "https://hevy.com/api/token"
BASE = os.environ.get(
    "PUBLIC_BASE",
    "https://plateau-breaker-o7cdqk3gzq-uw.a.run.app").rstrip("/")
LOCK = threading.Lock()


def _page(title: str, body: str) -> bytes:
    return ("<!doctype html><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title>"
            "<body style='font-family:sans-serif;max-width:680px;margin:24px auto;"
            "padding:0 16px;color:#111'>" + body + "</body>").encode()


def landing() -> bytes:
    body = (
        "<h2>Plateau Breaker Agent</h2>"
        "<p>Your Hevy training data, analysed after every workout. Plateau "
        "Breaker watches each exercise's top-set strength trend, volume and "
        "RPE drift, and tells you — with the numbers shown — when you are "
        "progressing, plateauing, or accumulating fatigue.</p>"
        "<p>When a change is warranted, it proposes an exact set-level diff "
        "for your next routine. <strong>Nothing is written to your account "
        "without your per-item approval</strong>, and approvals only ever "
        "create a NEW routine — your existing routines are never edited.</p>"
        "<p style='margin:22px 0'><a href='/oauth/start' "
        "style='font-size:17px;padding:12px 22px;background:#111;color:#fff;"
        "border-radius:8px;text-decoration:none'>Connect your Hevy account</a> "
        "<a href='/demo' style='font-size:15px;padding:12px 18px;"
        "border:1px solid #111;color:#111;border-radius:8px;"
        "text-decoration:none'>See a live sample analysis</a></p>"
        "<p style='font-size:13px;color:#555'>Your data is never used to train "
        "AI models and never sold. Plateau Breaker is a guardrailed agent: "
        "its measurements are deterministic — every number reproducible from "
        "your logged workouts, zero hallucination — while the agent layer "
        "watches for new workouts, reasons over the evidence, and writes "
        "only what you approve. "
        "<a href='/privacy'>Privacy details</a>.</p>")
    return _page("Plateau Breaker Agent", body)


def oauth_start():
    state = secrets.token_hex(16)
    q = urllib.parse.urlencode({
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": BASE + "/oauth/callback",
        "state": state,
    })
    return AUTHORIZE_URL + "?" + q, state


def oauth_callback(code: str) -> str:
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "client_id": CLIENT_ID,
        "client_secret": sr._env_secret(),
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=body)
    with urllib.request.urlopen(req, timeout=25) as r:
        tokens = json.load(r)
    if "user_id" not in tokens:
        raise RuntimeError("token response missing user_id")
    uid = user_store.save_user(tokens)
    return user_store.create_session(uid)


def _proposals(uid: str, tokens: dict, refresh: bool):
    if not refresh:
        cached = user_store.load_proposals(uid)
        if cached:
            return cached["proposals"], cached.get("generated_at")
    with LOCK:
        props = loop.proposals_for(tokens, user_store.user_save_fn(uid))
    stamp = datetime.now(timezone.utc).isoformat()
    user_store.save_proposals(uid, props, stamp)
    return props, stamp


def _cards(props, form_action: str) -> str:
    cards = []
    for p in props:
        color = ui_mod.STATUS_COLOR.get(p["status"], "#111")
        ev = "".join(f"<li>{html.escape(e)}</li>" for e in p["evidence"])
        if p["actionable"]:
            checked = "checked" if p["status"] in ("PLATEAU", "FATIGUE") else ""
            control = (f"<label style='display:block;margin-top:10px'>"
                       f"<input type='checkbox' name='accept' "
                       f"value='{html.escape(p['exercise'], quote=True)}' {checked}> "
                       f"Apply this change</label>")
        else:
            control = ("<p style='color:#6b7280'>No change proposed for "
                       "this exercise.</p>")
        cards.append(
            f"<section style='border:1px solid #ddd;border-radius:10px;"
            f"padding:14px 16px;margin:12px 0'>"
            f"<h3 style='margin:0 0 4px'>{html.escape(p['exercise'])} "
            f"<span style='color:{color}'>{p['status']}</span></h3>"
            f"<ul style='margin:6px 0'>{ev}</ul>"
            f"<p style='margin:6px 0'><strong>Proposed:</strong> "
            f"{html.escape(p['change_summary'])}</p>{control}</section>")
    return (f"<form method='POST' action='{form_action}'>" + "".join(cards) +
            "<button type='submit' style='font-size:17px;padding:12px 22px;"
            "background:#111;color:#fff;border:0;border-radius:8px'>"
            "Apply accepted changes</button></form>")


DEMO_UID = "1c21db0a-ce48-472c-80dc-907be22ddada"  # plateaubreaker_dev


def demo_page() -> bytes:
    """Public read-only sample: the live test account's latest analysis,
    so judges can see real evidence cards without connecting an account."""
    cached = user_store.load_proposals(DEMO_UID)
    if not cached:
        return _page("Plateau Breaker — Sample",
                     "<p>No sample analysis is available right now. "
                     "<a href='/'>Back</a></p>")
    cards = []
    for p in cached["proposals"]:
        color = ui_mod.STATUS_COLOR.get(p["status"], "#111")
        ev = "".join(f"<li>{html.escape(e)}</li>" for e in p["evidence"])
        cards.append(
            f"<section style='border:1px solid #ddd;border-radius:10px;"
            f"padding:14px 16px;margin:12px 0'>"
            f"<h3 style='margin:0 0 4px'>{html.escape(p['exercise'])} "
            f"<span style='color:{color}'>{p['status']}</span></h3>"
            f"<ul style='margin:6px 0'>{ev}</ul>"
            f"<p style='margin:6px 0'><strong>Proposed:</strong> "
            f"{html.escape(p['change_summary'])}</p></section>")
    stamp = html.escape(cached.get("generated_at") or "")
    body = ("<h2>Plateau Breaker — Sample analysis (live test account)</h2>"
            "<p>This is a real analysis of a live Hevy account, refreshed "
            "automatically after every logged workout via webhook. In the "
            "full flow, each proposed change carries a checkbox and nothing "
            "is written until the account owner approves it item by item.</p>"
            f"<p style='font-size:13px;color:#555'>Analysis generated "
            f"{stamp}</p>" + "".join(cards) +
            "<p style='margin:22px 0'><a href='/oauth/start' "
            "style='font-size:17px;padding:12px 22px;background:#111;"
            "color:#fff;border-radius:8px;text-decoration:none'>"
            "Connect your Hevy account</a></p>"
            "<p style='font-size:13px'><a href='/privacy'>Privacy — how "
            "your Hevy data is used</a></p>")
    return _page("Plateau Breaker — Sample analysis", body)


def me_page(uid: str, refresh: bool) -> bytes:
    tokens = user_store.load_user(uid)
    if not tokens:
        return _page("Plateau Breaker",
                     "<p>Your connection was not found. "
                     "<a href='/'>Connect again</a>.</p>")
    props, stamp = _proposals(uid, tokens, refresh)
    who = html.escape(tokens.get("username") or "athlete")
    body = (f"<h2>Plateau Breaker — {who}</h2>"
            "<p>Every number below comes from your logged workouts. Nothing "
            "changes in your Hevy account until you tick the boxes and press "
            "Apply — and Apply always creates a NEW routine.</p>"
            f"<p style='font-size:13px;color:#555'>Analysis generated "
            f"{html.escape(stamp or '')} · "
            f"<a href='/me?refresh=1'>Re-run analysis now</a></p>"
            + _cards(props, "/me/apply") +
            "<p style='margin-top:20px;font-size:13px'>"
            "<a href='/privacy'>Privacy — how your Hevy data is used</a></p>")
    return _page("Plateau Breaker — Review", body)


def me_apply(uid: str, accepted: list) -> bytes:
    tokens = user_store.load_user(uid)
    if not tokens:
        return _page("Plateau Breaker",
                     "<p>Your connection was not found. "
                     "<a href='/'>Connect again</a>.</p>")
    cached = user_store.load_proposals(uid)
    props = cached["proposals"] if cached else []
    try:
        with LOCK:
            result = loop.apply_for(tokens, user_store.user_save_fn(uid),
                                    props, accepted)
    except loop.RoutineLimitError:
        return _page("Plateau Breaker — Routine limit",
                     "<h2>Hevy routine limit reached</h2>"
                     "<p>Your Hevy account already has 4 routines — the "
                     "free-plan maximum — so Hevy refused the new routine. "
                     "Nothing was changed.</p>"
                     "<p>Delete one routine in Hevy (for example an old "
                     "Plateau Breaker routine you no longer need), then "
                     "come back and press Apply again.</p>"
                     "<p><a href='/me'>Back to your review</a></p>")
    except Exception as e:
        print(f"me_apply failed: {e}", flush=True)
        return _page("Plateau Breaker — Apply failed",
                     "<h2>Apply failed</h2>"
                     "<p>Something went wrong while talking to Hevy, so "
                     "the new routine was not confirmed. Check your Hevy "
                     "routines before retrying.</p>"
                     "<p><a href='/me'>Back to your review</a></p>")
    if result.get("applied"):
        msg = (f"<h2>Done — new routine created</h2>"
               f"<p><strong>{html.escape(result['title'])}</strong></p>"
               f"<p>Exercises written: "
               f"{html.escape(', '.join(result['exercises']))}. Verified by "
               f"reading the routine back from Hevy: "
               f"{result['verified_exercises']} exercises, "
               f"sets {result['verified_sets']}.</p>")
    else:
        msg = ("<h2>Nothing applied</h2><p>No actionable change was "
               "accepted, so nothing was written to Hevy.</p>")
    return _page("Plateau Breaker — Applied",
                 msg + "<p><a href='/me'>Back to your review</a></p>")
