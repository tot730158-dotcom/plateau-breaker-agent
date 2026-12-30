"""Combined Cloud Run server: approval UI + webhook receiver on $PORT.

Routes (token-gated, tokens from env UI_TOKEN/WH_TOKEN or the local files):
  GET  /<ui_token>            approval UI
  POST /<ui_token>/apply      apply accepted diffs
  GET  /<ui_token>/privacy    privacy page
  POST /wh/<wh_token>         Hevy webhook (HMAC verified)
  GET  /health               plain 200

Secrets come from environment variables on Cloud Run
(HEVY_CLIENT_SECRET, HEVY_TOKENS_JSON seed) and from the local files in
dev. Token refresh writes back to .tokens.json on the (ephemeral) FS;
with min/max instances = 1 the pair survives for the instance's life.
"""
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import ui as ui_mod  # noqa: E402
import webhook_receiver as wh_mod  # noqa: E402
import product  # noqa: E402
import user_store  # noqa: E402

UI_TOKEN = os.environ.get("UI_TOKEN") or ui_mod.TOKEN
WH_TOKEN = os.environ.get("WH_TOKEN") or wh_mod.TOKEN
# Both modules resolve their token globals at request time; align them once.
ui_mod.TOKEN = UI_TOKEN
wh_mod.TOKEN = WH_TOKEN


class H(BaseHTTPRequestHandler):
    def _cookies(self) -> dict:
        out = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                out[k] = v
        return out

    def _redirect(self, location: str, cookies: list | None = None):
        self.send_response(302)
        self.send_header("Location", location)
        for c in cookies or []:
            self.send_header("Set-Cookie", c)
        self.end_headers()

    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        parsed = urlparse(self.path)
        path, qs = parsed.path, parse_qs(parsed.query)
        if path == "/health":
            self.send_response(200); self.end_headers()
            self.wfile.write(b"ok"); return
        if path == "/":
            return self._send(product.landing())
        if path == "/privacy":
            return self._send(ui_mod._page(
                ui_mod.PRIVACY_HTML + "<p><a href='/'>Back</a></p>"))
        if path == "/demo":
            return self._send(product.demo_page())
        if path == "/oauth/start":
            location, state = product.oauth_start()
            return self._redirect(location, [
                f"pb_state={state}; Path=/; HttpOnly; Secure; "
                f"SameSite=Lax; Max-Age=600"])
        if path == "/oauth/callback":
            code = (qs.get("code") or [None])[0]
            state = (qs.get("state") or [None])[0]
            if not code or not state or \
                    state != self._cookies().get("pb_state"):
                return self._send(product._page(
                    "Plateau Breaker",
                    "<p>Sign-in link invalid or expired. "
                    "<a href='/'>Start again</a>.</p>"))
            try:
                sid = product.oauth_callback(code)
            except Exception as e:
                print(f"oauth callback failed: {e}", flush=True)
                return self._send(product._page(
                    "Plateau Breaker",
                    "<p>Hevy sign-in failed. <a href='/'>Try again</a>.</p>"))
            return self._redirect("/me", [
                f"pb_session={sid}; Path=/; HttpOnly; Secure; "
                f"SameSite=Lax; Max-Age=2592000",
                "pb_state=; Path=/; Max-Age=0"])
        if path == "/me":
            uid = user_store.session_user(self._cookies().get("pb_session"))
            if not uid:
                return self._redirect("/")
            return self._send(product.me_page(
                uid, refresh=qs.get("refresh") == ["1"]))
        if path == f"/{UI_TOKEN}/privacy":
            return self._send(ui_mod._page(
                ui_mod.PRIVACY_HTML + f"<p><a href='/{UI_TOKEN}'>Back to review</a></p>"))
        if path == f"/{UI_TOKEN}":
            if qs.get("refresh") == ["1"]:
                import loop as loop_mod
                loop_mod.refresh_state()
            return self._send(ui_mod._render())
        self.send_response(404); self.end_headers()

    def do_POST(self):
        from urllib.parse import urlparse
        path = urlparse(self.path).path
        if path == f"/wh/{WH_TOKEN}":
            return wh_mod.H.do_POST(self)
        if path == "/me/apply":
            uid = user_store.session_user(self._cookies().get("pb_session"))
            if not uid:
                return self._redirect("/")
            length = int(self.headers.get("Content-Length") or 0)
            import urllib.parse as up
            form = up.parse_qs(self.rfile.read(length).decode())
            return self._send(product.me_apply(uid, form.get("accept", [])))
        if path == f"/{UI_TOKEN}/apply":
            return ui_mod.H.do_POST(self)
        self.send_response(404); self.end_headers()

    def _send(self, data: bytes):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"combined server on 0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
