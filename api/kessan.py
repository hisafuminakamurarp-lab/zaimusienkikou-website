"""会員・理事向けの決算書ページ（/kessan）。ID・パスワードを入れた人にだけ表示する。

このリポジトリは誰でも見られるため、決算の数字・ID・パスワードはここに書かない。
Vercelの環境変数だけに置く: KESSAN_ID / KESSAN_PASS（12文字以上） / KESSAN_DATA（表の中身）
どれかが欠けていれば、何も表示しない。パスワードを変えると、ログイン中の人も全員入り直しになる。
"""
import base64
import hashlib
import hmac
import html
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs

SHELL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_lib", "kessan_shell.html")
COOKIE = "kessan"
HOURS = 8
MIN_PASS = 12
MAX_BODY = 4096


def settings():
    uid = os.environ.get("KESSAN_ID", "").strip()
    pw = os.environ.get("KESSAN_PASS", "").strip()
    raw = os.environ.get("KESSAN_DATA", "").strip()
    # 値そのものは記録しない。どの設定が足りないかだけを残す
    ng = [k for k, bad in (("KESSAN_ID", not uid), ("KESSAN_PASS", len(pw) < MIN_PASS), ("KESSAN_DATA", not raw)) if bad]
    if ng:
        print("kessan: 設定が条件に合わない:", ", ".join(ng), file=sys.stderr, flush=True)
        return None
    try:
        data = json.loads(base64.b64decode(raw).decode("utf-8"))
    except ValueError:
        print("kessan: KESSAN_DATA を読み取れない", file=sys.stderr, flush=True)
        return None
    return uid, pw, data


def same(a, b):
    h = lambda s: hashlib.sha256(s.encode("utf-8")).digest()
    return hmac.compare_digest(h(a), h(b))


def sign(uid, pw, exp):
    key = hashlib.sha256(("kessan-cookie\0" + uid + "\0" + pw).encode("utf-8")).digest()
    return hmac.new(key, str(exp).encode("ascii"), hashlib.sha256).hexdigest()


def logged_in(cookie_header, uid, pw):
    for part in (cookie_header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name != COOKIE:
            continue
        exp, _, sig = value.partition(".")
        if exp.isascii() and exp.isdigit() and int(exp) > time.time() and same(sig, sign(uid, pw, exp)):
            return True
    return False


def login_view(message=""):
    err = f'<p class="form-error" role="alert" style="display:block">{html.escape(message)}</p>' if message else ""
    return f"""<section class="bg-off">
  <div class="container narrow">
    <div class="form-card kessan-login">
      <h2 class="section-title" style="font-size:24px">ログイン</h2>
      <div class="gold-divider"></div>
      <p class="section-sub" style="margin-bottom:28px">当機構からお知らせしたIDとパスワードを入力してください。</p>
      <form method="post" action="/kessan">
        <div class="form-group"><label for="k-id">ID</label><input id="k-id" name="id" type="text" autocomplete="username" autocapitalize="none" required></div>
        <div class="form-group"><label for="k-pass">パスワード</label><input id="k-pass" name="pass" type="password" autocomplete="current-password" required></div>
        <button type="submit" class="btn btn-primary">ログイン</button>
        {err}
      </form>
    </div>
  </div>
</section>
"""


def table(t):
    e = html.escape
    rows = "\n".join(
        f'        <tr class="{e(c)}"><td>{e(a)}</td><td>{e(b)}</td></tr>' for c, a, b in t["rows"])
    return f"""    <div class="bs-card">
      <div class="bs-head"><h2>{e(t["title"])}</h2><p>{e(t["date"])}（単位：円）</p></div>
      <table class="bs-table">
      <thead><tr><th scope="col">科目</th><th scope="col">金額</th></tr></thead>
      <tbody>
{rows}
      </tbody>
      </table>
    </div>
"""


def data_view(data):
    notes = "".join(f"<li>{html.escape(n)}</li>" for n in data["notes"])
    return f"""<section class="bg-off bs-section">
  <div class="narrow">
{"".join(table(t) for t in data["tables"])}
    <div class="legal bs-notes"><h2>注記（第1期・第2期共通）</h2><ul>{notes}</ul></div>
    <form method="post" action="/kessan" class="kessan-out"><input type="hidden" name="logout" value="1"><button type="submit" class="btn btn-secondary">ログアウト</button></form>
  </div>
</section>
"""


class handler(BaseHTTPRequestHandler):
    def reply(self, status, main, cookie=None):
        with open(SHELL, encoding="utf-8") as f:
            body = f.read().replace("<!--KESSAN_MAIN-->", main).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.security_headers(cookie)
        self.end_headers()
        self.wfile.write(body)

    def security_headers(self, cookie=None):
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)

    def redirect(self, cookie):
        self.send_response(303)
        self.send_header("Location", "/kessan")
        self.send_header("Content-Length", "0")
        self.security_headers(cookie)
        self.end_headers()

    def do_GET(self):
        conf = settings()
        if not conf:
            return self.reply(503, '<section><div class="container narrow"><p>ただいま準備中です。</p></div></section>')
        uid, pw, data = conf
        if logged_in(self.headers.get("Cookie"), uid, pw):
            return self.reply(200, data_view(data))
        self.reply(200, login_view())

    def do_POST(self):
        conf = settings()
        if not conf:
            return self.do_GET()
        uid, pw, _ = conf
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= MAX_BODY:
            return self.reply(400, login_view("送信内容を読み取れませんでした。"))
        form = parse_qs(self.rfile.read(size).decode("utf-8", "replace"))
        get = lambda k: form.get(k, [""])[0].strip()
        attrs = "; Path=/; HttpOnly; Secure; SameSite=Lax"
        if get("logout"):
            return self.redirect(f"{COOKIE}=; Max-Age=0{attrs}")
        ok_id, ok_pw = same(get("id"), uid), same(get("pass"), pw)
        if ok_id and ok_pw:
            exp = int(time.time()) + HOURS * 3600
            return self.redirect(f"{COOKIE}={exp}.{sign(uid, pw, exp)}; Max-Age={HOURS * 3600}{attrs}")
        time.sleep(1)  # 総当たりを遅くする
        self.reply(401, login_view("IDまたはパスワードが違います。"))

    def log_message(self, *args):
        pass
