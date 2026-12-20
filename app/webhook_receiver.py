"""Webhook probe receiver: verifies Hevy-Signature (HMAC-SHA256 keyed with
the client secret), logs events to webhook_events.jsonl, replies 200 fast.
Serves only at /wh/<token> (token from token.txt, created on first run).
"""
import hashlib
import hmac
import json
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).parent
LOG = HERE / "webhook_events.jsonl"
TOKEN_FILE = HERE / "wh_token.txt"
ENV_PATH = HERE.parent / "app" / ".env.local"

if not TOKEN_FILE.exists():
    TOKEN_FILE.write_text(secrets.token_hex(16))
    TOKEN_FILE.chmod(0o600)
TOKEN = TOKEN_FILE.read_text().strip()


def _secret() -> str:
    import os
    if os.environ.get("HEVY_CLIENT_SECRET"):
        return os.environ["HEVY_CLIENT_SECRET"].strip()
    for line in ENV_PATH.read_text().splitlines():
        if line.startswith("HEVY_CLIENT_SECRET="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("secret missing")


SECRET = _secret()


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != f"/wh/{TOKEN}":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        sig = self.headers.get("Hevy-Signature") or ""
        expected = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
        ok = hmac.compare_digest(sig, expected)
        try:
            body = json.loads(raw or b"{}")
        except Exception:
            body = {"_unparsed": True}
        with LOG.open("a") as f:
            f.write(json.dumps({"signature_valid": ok, "body": body}) + "\n")
        # Respond within Hevy's 5s window: all durable writes and the
        # re-analysis happen in a background thread AFTER the 200.
        import threading
        def _persist():
            try:
                import token_store
                token_store.save_status({
                    "type": body.get("type"), "workoutId": body.get("workoutId"),
                    "userId": body.get("userId"), "signature_valid": ok})
            except Exception:
                pass
            if not (ok and body.get("type") == "workout.created"):
                return
            uid = body.get("userId")
            try:
                sys.path.insert(0, str(HERE))
                import loop
                loop.refresh_state()  # dev-account demo state
            except Exception:
                pass
            # Connected product user: refresh their own proposals too.
            try:
                import user_store
                import product as product_mod
                tokens = user_store.load_user(uid) if uid else None
                if tokens:
                    from datetime import datetime, timezone
                    with product_mod.LOCK:
                        props = loop.proposals_for(
                            tokens, user_store.user_save_fn(uid))
                    user_store.save_proposals(
                        uid, props, datetime.now(timezone.utc).isoformat())
            except Exception:
                pass
        threading.Thread(target=_persist, daemon=True).start()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"listening on 127.0.0.1:7686 path /wh/{TOKEN}", flush=True)
    HTTPServer(("127.0.0.1", 7686), H).serve_forever()
