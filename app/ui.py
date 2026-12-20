"""Minimal approval UI for Plateau Breaker (competition demo surface).

Serves at /<token> (token in ui_token.txt, created on first run, chmod 600).
GET  /<token>         -> evidence cards + per-item accept checkboxes
POST /<token>/apply   -> writes ONE new routine with the accepted diffs only,
                         then shows the verified result. Nothing is written
                         without an explicit Apply click.
"""
import html
import json
import secrets
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import loop  # noqa: E402

TOKEN_FILE = HERE / "ui_token.txt"
if not TOKEN_FILE.exists():
    TOKEN_FILE.write_text(secrets.token_hex(16))
    TOKEN_FILE.chmod(0o600)
TOKEN = TOKEN_FILE.read_text().strip()

STATUS_COLOR = {"PLATEAU": "#b45309", "FATIGUE": "#b91c1c",
                "PROGRESSING": "#15803d", "INSUFFICIENT_DATA": "#6b7280"}


def _page(body: str) -> bytes:
    return ("<!doctype html><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Plateau Breaker — Review</title>"
            "<body style='font-family:sans-serif;max-width:680px;margin:24px auto;"
            "padding:0 16px;color:#111'>" + body + "</body>").encode()


def _cached_proposals():
    """Serve the last computed proposals; only fetch live when no cache
    exists on this instance (webhook events keep the cache fresh)."""
    cache = loop.STATE_DIR / "proposals.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text())["proposals"]
        except Exception:
            pass
    return loop.refresh_state()


def _render() -> bytes:
    props = _cached_proposals()
    cards = []
    for p in props:
        color = STATUS_COLOR.get(p["status"], "#111")
        ev = "".join(f"<li>{html.escape(e)}</li>" for e in p["evidence"])
        if p["actionable"]:
            checked = "checked" if p["status"] in ("PLATEAU", "FATIGUE") else ""
            control = (f"<label style='display:block;margin-top:10px'>"
                       f"<input type='checkbox' name='accept' "
                       f"value='{html.escape(p['exercise'], quote=True)}' {checked}> "
                       f"Apply this change</label>")
        else:
            control = "<p style='color:#6b7280'>No change proposed for this exercise.</p>"
        cards.append(
            f"<section style='border:1px solid #ddd;border-radius:10px;"
            f"padding:14px 16px;margin:12px 0'>"
            f"<h3 style='margin:0 0 4px'>{html.escape(p['exercise'])} "
            f"<span style='color:{color}'>{p['status']}</span></h3>"
            f"<ul style='margin:6px 0'>{ev}</ul>"
            f"<p style='margin:6px 0'><strong>Proposed:</strong> "
            f"{html.escape(p['change_summary'])}</p>{control}</section>")
    applied = ""
    af = loop.STATE_DIR / "applied.json"
    if af.exists():
        a = json.loads(af.read_text())
        if a.get("applied"):
            applied = (f"<p style='background:#ecfdf5;border:1px solid #a7f3d0;"
                       f"padding:10px;border-radius:8px'>Last applied routine: "
                       f"<strong>{html.escape(a['title'])}</strong> "
                       f"({len(a['exercises'])} exercises, verified on Hevy).</p>")
    body = ("<h2>Plateau Breaker — Weekly Review</h2>"
            "<p>Every number below comes from your logged workouts. "
            "Nothing changes in your Hevy account until you tick the boxes "
            "and press Apply — and Apply always creates a NEW routine, "
            "never edits an existing one.</p>" + applied +
            f"<form method='POST' action='/{TOKEN}/apply'>" + "".join(cards) +
            "<button type='submit' style='font-size:17px;padding:12px 22px;"
            "background:#111;color:#fff;border:0;border-radius:8px'>"
            "Apply accepted changes</button></form>"
            f"<p style='margin-top:20px;font-size:13px'>"
            f"<a href='/{TOKEN}/privacy'>Privacy — how your Hevy data is used</a></p>")
    return _page(body)


PRIVACY_HTML = """<h2>Privacy</h2>
<p>Plateau Breaker reads your Hevy workouts and routines only to compute
progression analysis (estimated 1RM trends, training volume, RPE drift) and
to prepare proposed routine changes for your review.</p>
<ul>
<li><strong>No model training:</strong> your workout data is never used to
train AI models.</li>
<li><strong>No selling or sharing:</strong> your data is never sold and never
shared with third parties.</li>
<li><strong>You approve every change:</strong> the app never writes to your
Hevy account without your explicit per-item approval, and it only ever
creates NEW routines — it never edits or deletes your existing ones.</li>
<li><strong>Disconnecting deletes:</strong> revoke the app in Hevy at any
time; on disconnect, stored access tokens are deleted.</li>
<li><strong>Deterministic analysis:</strong> all numbers and proposed changes
come from a fixed rules engine over your logged data, so results are
reproducible and auditable.</li>
</ul>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == f"/{TOKEN}/privacy":
            data = _page(PRIVACY_HTML + f"<p><a href='/{TOKEN}'>Back to review</a></p>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path != f"/{TOKEN}":
            self.send_response(404); self.end_headers(); return
        data = _render()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != f"/{TOKEN}/apply":
            self.send_response(404); self.end_headers(); return
        length = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(length).decode())
        accepted = form.get("accept", [])
        try:
            result = loop.apply_proposals(accepted)
        except loop.RoutineLimitError:
            data = _page("<h2>Hevy routine limit reached</h2>"
                         "<p>This account already has 4 routines (the "
                         "free-plan maximum), so Hevy refused the new "
                         "routine. Nothing was changed. Delete one routine "
                         "in Hevy, then press Apply again.</p>"
                         f"<p><a href='/{TOKEN}'>Back to review</a></p>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        except Exception as e:
            print(f"admin apply failed: {e}", flush=True)
            data = _page("<h2>Apply failed</h2><p>Something went wrong "
                         "while talking to Hevy; the new routine was not "
                         "confirmed. Check Hevy before retrying.</p>"
                         f"<p><a href='/{TOKEN}'>Back to review</a></p>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if result.get("applied"):
            msg = (f"<h2>Done — new routine created</h2>"
                   f"<p><strong>{html.escape(result['title'])}</strong></p>"
                   f"<p>Exercises written: {html.escape(', '.join(result['exercises']))}. "
                   f"Verified by reading the routine back from Hevy: "
                   f"{result['verified_exercises']} exercises, "
                   f"sets {result['verified_sets']}.</p>")
        else:
            msg = ("<h2>Nothing applied</h2><p>No actionable change was "
                   "accepted, so nothing was written to Hevy.</p>")
        data = _page(msg + f"<p><a href='/{TOKEN}'>Back to review</a></p>")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"approval UI on 127.0.0.1:7687 path /{TOKEN}", flush=True)
    HTTPServer(("127.0.0.1", 7687), H).serve_forever()
