"""Google login + owner/member roles for Master Agent (stdlib only).

Env vars (Render > Environment):
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET  (Google Cloud OAuth web client)
  OWNER_EMAILS   comma list, e.g. tahsantaho@gmail.com,tahotest1@gmail.com
  SESSION_SECRET long random string (cookie signing)
  OWNER_TOKEN    existing fallback, kept until OAuth verified live
  APP_BASE_URL   https://tahsan-master-agent.onrender.com

Flow: /auth/login -> Google -> /auth/callback?code=.. -> session cookie.
Roles: owner (email in OWNER_EMAILS) > member (in members.json, granted
permissions) > viewer (logged in, no grant) > guest (not logged in).
Permissions: run_workflow, final_ok, manage_members, change_schedule,
view_projects. Owner has all. Enforce in backend on every POST.
"""
import base64, hashlib, hmac, json, os, secrets, time
import urllib.parse, urllib.request

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"
PERMISSIONS = ["run_workflow", "final_ok", "manage_members",
               "change_schedule", "view_projects"]
SESSION_TTL = 30 * 24 * 3600  # 30 days


def owner_emails():
    return {e.strip().lower() for e in
            os.getenv("OWNER_EMAILS", "").split(",") if e.strip()}


def oauth_configured():
    return bool(os.getenv("GOOGLE_CLIENT_ID") and
                os.getenv("GOOGLE_CLIENT_SECRET"))


def redirect_uri():
    base = os.getenv("APP_BASE_URL",
                     "https://tahsan-master-agent.onrender.com").rstrip("/")
    return base + "/auth/callback"


def login_url(state=None):
    """Google sign-in URL; state prevents CSRF, store it in a cookie."""
    state = state or secrets.token_urlsafe(24)
    q = urllib.parse.urlencode({
        "client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
        "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": "openid email profile", "state": state,
        "prompt": "select_account"})
    return GOOGLE_AUTH + "?" + q, state


def exchange_code(code, _post=None):
    """Auth code -> tokens. _post injectable for tests."""
    data = urllib.parse.urlencode({
        "code": code, "client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
        "client_secret": os.getenv("GOOGLE_CLIENT_SECRET", ""),
        "redirect_uri": redirect_uri(),
        "grant_type": "authorization_code"}).encode()
    if _post:
        return _post(GOOGLE_TOKEN, data)
    req = urllib.request.Request(GOOGLE_TOKEN, data=data)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def verify_id_token(id_token, _get=None):
    """Verify via Google tokeninfo (checks signature+expiry server-side).
    Returns claims dict or None. Audience must equal our client id."""
    url = GOOGLE_TOKENINFO + "?id_token=" + urllib.parse.quote(id_token)
    try:
        if _get:
            claims = _get(url)
        else:
            with urllib.request.urlopen(url, timeout=20) as r:
                claims = json.loads(r.read())
    except Exception:
        return None
    if claims.get("aud") != os.getenv("GOOGLE_CLIENT_ID", ""):
        return None
    if claims.get("email_verified") not in ("true", True):
        return None
    if int(claims.get("exp", 0)) < time.time():
        return None
    return claims


# --- signed session cookie (no server storage; survives Render restart) ---
def _secret():
    return (os.getenv("SESSION_SECRET") or
            os.getenv("OWNER_TOKEN") or "dev-only-change-me").encode()


def make_session(email, name=""):
    payload = {"email": email.lower(), "name": name,
               "exp": int(time.time()) + SESSION_TTL}
    body = base64.urlsafe_b64encode(
        json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    return body + "." + sig


def read_session(cookie_value):
    if not cookie_value or "." not in cookie_value:
        return None
    body, sig = cookie_value.rsplit(".", 1)
    good = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, good):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(
            body + "=" * (-len(body) % 4)))
    except Exception:
        return None
    if payload.get("exp", 0) < time.time():
        return None
    return payload


def session_cookie(value):
    return (f"ma_session={value}; Path=/; Max-Age={SESSION_TTL}; "
            "HttpOnly; Secure; SameSite=Lax")


# --- members / roles / permissions ---
def load_members(path="members.json"):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_members(members, path="members.json"):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(members, f, ensure_ascii=False, indent=1)


def role_of(email, members=None):
    if not email:
        return "guest"
    email = email.lower()
    if email in owner_emails():
        return "owner"
    m = (members or {}).get(email)
    return "member" if m else "viewer"


def can(email, permission, members=None):
    role = role_of(email, members)
    if role == "owner":
        return True
    if role == "member":
        return permission in (members or {}).get(email.lower(), {}).get(
            "permissions", [])
    if role == "viewer":
        return permission == "view_projects"
    return False


def authorize(headers, permission, members=None):
    """(allowed, identity) — session cookie first, owner-token fallback."""
    cookie = headers.get("Cookie", "") if hasattr(headers, "get") else ""
    value = ""
    for part in cookie.split(";"):
        if part.strip().startswith("ma_session="):
            value = part.strip()[len("ma_session="):]
    sess = read_session(value)
    if sess:
        return can(sess["email"], permission, members), sess
    token = os.getenv("OWNER_TOKEN", "").strip()
    given = (headers.get("X-Owner-Token", "") or "").strip() \
        if hasattr(headers, "get") else ""
    if token and given and hmac.compare_digest(given, token):
        return True, {"email": "owner-token", "name": "Owner (token)"}
    return False, None


if __name__ == "__main__":  # mocked self-tests, no network, no signup
    os.environ.update(GOOGLE_CLIENT_ID="cid.apps.googleusercontent.com",
                      OWNER_EMAILS="tahsantaho@gmail.com,tahotest1@gmail.com",
                      SESSION_SECRET="test-secret", OWNER_TOKEN="tok123")
    url, st = login_url()
    assert "accounts.google.com" in url and st in url
    assert redirect_uri().endswith("/auth/callback")
    claims = verify_id_token("x", _get=lambda u: {
        "aud": "cid.apps.googleusercontent.com", "email_verified": "true",
        "exp": str(int(time.time()) + 600), "email": "tahsantaho@gmail.com"})
    assert claims["email"] == "tahsantaho@gmail.com"
    assert verify_id_token("x", _get=lambda u: {"aud": "other"}) is None
    tok = exchange_code("c", _post=lambda u, d: {"id_token": "abc"})
    assert tok["id_token"] == "abc"
    s = make_session("TahsanTaho@gmail.com", "Tahsan")
    assert read_session(s)["email"] == "tahsantaho@gmail.com"
    assert read_session(s[:-2] + "zz") is None  # tamper rejected
    members = {"friend@gmail.com": {"permissions": ["run_workflow"]}}
    assert role_of("tahotest1@gmail.com", members) == "owner"
    assert can("tahsantaho@gmail.com", "manage_members", members)
    assert can("friend@gmail.com", "run_workflow", members)
    assert not can("friend@gmail.com", "final_ok", members)
    assert can("stranger@gmail.com", "view_projects", members)
    assert not can("stranger@gmail.com", "run_workflow", members)
    assert not can(None, "view_projects", members)
    ok, who = authorize({"Cookie": "ma_session=" + s}, "final_ok", members)
    assert ok and who["email"] == "tahsantaho@gmail.com"
    ok, _ = authorize({"X-Owner-Token": "tok123"}, "final_ok", members)
    assert ok  # fallback until OAuth live
    ok, _ = authorize({"X-Owner-Token": "wrong"}, "final_ok", members)
    assert not ok
    print("auth_google.py: all mocked tests PASS")
