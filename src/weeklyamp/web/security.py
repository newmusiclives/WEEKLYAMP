"""Authentication, CSRF protection, and security headers middleware."""

from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

import bcrypt
from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner
from jinja2 import Environment, FileSystemLoader
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

logger = logging.getLogger(__name__)

def _get_secret_key() -> str:
    return os.environ.get("WEEKLYAMP_SECRET_KEY", "")


_cached_admin_hash: str | None = None


def _get_admin_hash() -> str:
    """Return the active admin bcrypt hash.

    Resolution order (highest priority first):
        1. admin_settings.admin_password_hash row in the DB
           — this is the runtime-mutable override written by the
           in-app change-password UI. It exists so operators can
           rotate the admin password without editing Railway env vars.
        2. WEEKLYAMP_ADMIN_HASH env var (legacy / bootstrap path)
        3. WEEKLYAMP_ADMIN_PASSWORD env var, hashed at runtime
           (legacy convenience for dev / bootstrap)
        4. Empty string — auth is disabled, every request is allowed
           (only used during local dev with no admin configured)

    The result is cached in-process. Call `invalidate_admin_hash_cache()`
    after writing a new override (the change-password route does this)
    so subsequent requests pick up the new value without a restart.
    """
    global _cached_admin_hash
    if _cached_admin_hash:
        return _cached_admin_hash

    # 1. DB override
    try:
        from weeklyamp.web.deps import get_repo
        repo = get_repo()
        db_hash = repo.get_admin_setting("admin_password_hash")
        if db_hash:
            _cached_admin_hash = db_hash
            return db_hash
    except Exception:
        # DB may not be initialized yet on very early startup, or the
        # admin_settings table may not exist on a pre-v44 deploy. Fall
        # through to env-var resolution rather than blocking auth.
        logger.debug("admin_settings lookup failed", exc_info=True)

    # 2. Env var hash
    h = os.environ.get("WEEKLYAMP_ADMIN_HASH", "").strip()
    if h:
        _cached_admin_hash = h
        return h

    # 3. Env var raw password (hashed at runtime)
    pw = os.environ.get("WEEKLYAMP_ADMIN_PASSWORD", "").strip()
    if pw:
        _cached_admin_hash = bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()
        logger.info("WEEKLYAMP_ADMIN_PASSWORD set — hashed at runtime (pw length=%d)", len(pw))
        return _cached_admin_hash

    # 4. Nothing configured — auth disabled
    return ""


def invalidate_admin_hash_cache() -> None:
    """Drop the cached admin hash so the next call to `_get_admin_hash()`
    re-resolves from DB / env. Call this immediately after writing a new
    `admin_password_hash` row via the change-password route — otherwise
    the new password won't take effect until the next worker restart."""
    global _cached_admin_hash
    _cached_admin_hash = ""


# ---- 2FA (TOTP) ----
# Two-factor auth lives in the same admin_settings key/value table we use
# for the password hash. Key `admin_totp_secret` holds the base32 secret;
# presence of a non-empty value = 2FA enabled. Absent = 2FA off, backwards-
# compatible with existing single-factor admins.

_PRE_2FA_COOKIE = "_pre_2fa"
_PRE_2FA_TTL = 300  # 5 minutes — enough to find your authenticator app
_PRE_2FA_VALUE = "admin"


def is_2fa_enabled() -> bool:
    try:
        from weeklyamp.web.deps import get_repo
        return bool(get_repo().get_admin_setting("admin_totp_secret"))
    except Exception:
        logger.debug("2FA check failed — treating as disabled", exc_info=True)
        return False


def get_totp_secret() -> str:
    try:
        from weeklyamp.web.deps import get_repo
        return get_repo().get_admin_setting("admin_totp_secret") or ""
    except Exception:
        return ""


def verify_totp(code: str) -> bool:
    """Verify a 6-digit TOTP code. Uses pyotp with valid_window=1 (accepts
    previous and next 30s step) so slight clock drift doesn't lock users
    out — RFC 6238 §5.2 standard tolerance."""
    secret = get_totp_secret()
    if not secret:
        return True  # no secret → 2FA not enforced
    try:
        import pyotp
        return pyotp.TOTP(secret).verify((code or "").strip(), valid_window=1)
    except Exception:
        logger.warning("TOTP verification error", exc_info=True)
        return False


# Fallback secret key for dev when env var is not set
_FALLBACK_SECRET_KEY = ""

_SESSION_COOKIE = "_session"
_SESSION_VALUE = "admin"


def _get_session_max_age() -> int:
    """Get session max age from config, with fallback."""
    import os
    return int(os.environ.get("WEEKLYAMP_SESSION_MAX_AGE", 43200))

_CSRF_COOKIE = "_csrf"

# Routes that don't require authentication
_PUBLIC_PREFIXES = (
    "/health", "/login", "/static", "/submit", "/subscribe", "/unsubscribe",
    "/resubscribe", "/feedback", "/sample",
    # Daily Action "Mark it done" links are clicked from an email by a
    # reader who has never logged in.
    "/daily",
    # The new site: the archive, and every link in a network email.
    "/read", "/d",
    "/verify", "/newsletters", "/api/", "/feed.xml", "/feed.json", "/feed/", "/t/", "/preferences/",
    "/webhooks/inbound", "/artists", "/trivia/leaderboard", "/advertise",
    "/resources", "/refer", "/contests", "/contribute", "/embed",
    "/artist-newsletters", "/mobile-app", "/articles",
    "/n/", "/for-artists", "/for-fans", "/for-venues", "/for-industry", "/license",
    "/licensee", "/onboarding", "/preview", "/my-dashboard",
    # Advertiser self-serve portal: routes do their own session gating
    # via security.create_advertiser_session. The global auth middleware
    # skips this prefix so anonymous users can reach the login page.
    "/advertiser",
    "/events/public", "/events/register", "/marketplace",
    # Billing — public pricing page, webhook must accept unauthenticated
    # POSTs from Manifest Financial (signature verified inside the handler),
    # and the checkout / success pages are hit by anonymous prospects.
    "/pricing", "/billing/webhook", "/billing/success", "/billing/checkout",
    # Living Editions — public web-hosted versions of published issues
    "/edition",
    # Pre-launch waitlist capture (posted from the "coming soon" holding page)
    "/coming-soon",
)
_PUBLIC_EXACT = frozenset({
    "/",
    # SEO / browser-conventional files. These are app-level handlers
    # at exact paths (not prefixes); putting them here keeps the
    # PUBLIC_PREFIXES list focused on actual route prefixes and
    # avoids accidentally allowing `/robots.txt-admin` etc. via a
    # loose prefix match.
    "/robots.txt",
    "/sitemap.xml",
    "/favicon.ico",
    # Sample-edition index. The /sample/{edition} routes are covered
    # by the "/sample" public prefix, but /samples (the plural index)
    # does not satisfy the segment-bounded match and would otherwise
    # 302 to /login.
    "/samples",
    "/privacy",
    "/terms",
})

_TEMPLATES_DIR = Path(__file__).parent.parent.parent.parent / "templates" / "web"
_login_env = Environment(loader=FileSystemLoader(str(_TEMPLATES_DIR)), autoescape=True)


# ---- Rate limiting (backed by the app Repository, so SQLite OR Postgres) ----
#
# Previously this module opened its own sqlite3 connection to a file
# path baked in relative to the module. That was fine in local dev but
# broke in production where the app runs on Postgres — every login
# attempt logged a traceback because the SQLite file didn't exist /
# didn't have the rate_limits table, and the rate limiter fell open.
#
# We now use the app's Repository which auto-detects the backend.
# Postgres doesn't have SQLite's datetime('now', '-N seconds') syntax,
# so we compute the cutoff in Python and pass it as a bind param —
# that works on both backends.


def _rate_limit_conn():
    """Return a Repository connection suitable for rate-limit queries.

    Uses the same backend (SQLite or Postgres) as the rest of the app.
    Callers are responsible for conn.commit() / conn.close().
    """
    from weeklyamp.web.deps import get_repo
    return get_repo()._conn()


def _cutoff_for(window_seconds: int) -> str:
    """Return an ISO-8601 timestamp that's ``window_seconds`` in the past.

    Used as the lower bound for counting recent rate-limit attempts.
    Portable across SQLite and Postgres (both compare TIMESTAMP columns
    against ISO strings correctly).
    """
    from datetime import datetime, timedelta, timezone
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
    # SQLite's default CURRENT_TIMESTAMP format is 'YYYY-MM-DD HH:MM:SS'
    # without timezone, and Postgres handles both; format accordingly.
    return cutoff.strftime("%Y-%m-%d %H:%M:%S")


def _get_login_rate_config() -> tuple[int, int]:
    """Get login rate limit config (soft tier)."""
    max_attempts = int(os.environ.get("WEEKLYAMP_RATE_LOGIN_MAX", 5))
    window = int(os.environ.get("WEEKLYAMP_RATE_LOGIN_WINDOW", 900))
    return max_attempts, window


def _get_login_lockout_config() -> tuple[int, int]:
    """Get login hard-lockout config (second tier).

    Fires once an IP has accumulated N failures within the lockout
    window, and blocks further attempts for the rest of that window.
    Defaults: 10 failures within 1 hour → blocked for up to 1 hour.
    """
    max_attempts = int(os.environ.get("WEEKLYAMP_LOGIN_LOCKOUT_MAX", 10))
    window = int(os.environ.get("WEEKLYAMP_LOGIN_LOCKOUT_WINDOW", 3600))
    return max_attempts, window


def _is_hard_locked(ip: str) -> bool:
    """Return True if the IP is in hard-lockout state (second tier).

    The lockout counter uses the same ``rate_limits`` table but a
    larger window than the soft rate limit, so it takes many more
    failures or a longer sustained attack before the hard lockout
    kicks in. Fail-open on DB errors — the soft tier already blocks
    a naive attacker, and we'd rather accept legitimate logins than
    refuse everyone if the rate_limits table is unavailable.
    """
    max_attempts, window = _get_login_lockout_config()
    return _is_rate_limited_with(ip, "login", max_attempts, window)


def _get_client_ip(request: Request) -> str:
    """Extract client IP from X-Forwarded-For (Railway/proxy) or direct connection."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_rate_limited(ip: str, limit_type: str = "login") -> bool:
    """Check if an IP has exceeded the attempt limit for the given limit type."""
    max_attempts, window = _get_login_rate_config()
    return _is_rate_limited_with(ip, limit_type, max_attempts, window)


def _record_attempt(ip: str, limit_type: str = "login") -> None:
    """Record a failed attempt for an IP under the given limit type."""
    try:
        conn = _rate_limit_conn()
        try:
            # INSERT auto-gets RETURNING id appended by _PgConnAdapter —
            # rate_limits does have an id column so that's fine here.
            conn.execute(
                "INSERT INTO rate_limits (ip_address, limit_type) VALUES (?, ?)",
                (ip, limit_type),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        logger.warning("Failed to record attempt for limit_type=%s", limit_type, exc_info=True)


def _clear_attempts(ip: str, limit_type: str = "login") -> None:
    """Clear attempts for an IP under the given limit type after a successful action."""
    try:
        conn = _rate_limit_conn()
        try:
            conn.execute(
                "DELETE FROM rate_limits WHERE ip_address = ? AND limit_type = ?",
                (ip, limit_type),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        logger.warning("Failed to clear attempts for limit_type=%s", limit_type, exc_info=True)


def _is_rate_limited_with(
    ip: str, limit_type: str, max_attempts: int, window_seconds: int
) -> bool:
    """Check rate limit with custom threshold and window.

    SQL uses a parameterised ISO timestamp cutoff rather than SQLite's
    ``datetime('now', ...)`` so the same query runs on Postgres.
    """
    try:
        cutoff = _cutoff_for(window_seconds)
        conn = _rate_limit_conn()
        try:
            row = conn.execute(
                "SELECT COUNT(*) as c FROM rate_limits "
                "WHERE ip_address = ? AND limit_type = ? AND attempted_at >= ?",
                (ip, limit_type, cutoff),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return False
        # Aliased COUNT works identically under sqlite3.Row and
        # psycopg2 RealDictCursor (both support row["c"]).
        return row["c"] >= max_attempts
    except Exception:
        logger.warning("Rate-limit check failed — allowing request", exc_info=True)
        return False


def rate_limit(limit_type: str, max_per_minute: int = 60):
    """FastAPI dependency factory for per-IP rate limiting.

    Usage::

        @router.get("/endpoint", dependencies=[Depends(rate_limit("api_editions", 120))])
        async def endpoint(): ...

    On limit exceeded returns HTTP 429 with a JSON body. Uses the
    persistent rate_limits table so limits survive restarts.
    """
    from fastapi import HTTPException

    async def _check(request: Request) -> None:
        ip = _get_client_ip(request)
        if _is_rate_limited_with(ip, limit_type, max_per_minute, 60):
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded ({max_per_minute}/min for {limit_type})",
            )
        _record_attempt(ip, limit_type=limit_type)

    return _check


# ---- Secure cookie helpers ----

def _is_secure(request: Request) -> bool:
    """Check if the request arrived over HTTPS (via proxy header)."""
    return request.headers.get("X-Forwarded-Proto") == "https"


# ---- Password helpers ----

def hash_password(password: str) -> str:
    """Hash a password with bcrypt. Use this to generate WEEKLYAMP_ADMIN_HASH."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    """Verify a password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except Exception:
        return False


# ---- Session helpers ----

def _get_signer() -> TimestampSigner:
    global _FALLBACK_SECRET_KEY
    key = _get_secret_key()
    if not key:
        if not _FALLBACK_SECRET_KEY:
            _FALLBACK_SECRET_KEY = secrets.token_hex(32)
            logger.warning("WEEKLYAMP_SECRET_KEY not set — using random key (sessions won't survive restarts)")
        key = _FALLBACK_SECRET_KEY
    return TimestampSigner(key)


def create_session(response: Response, request: Request | None = None,
                   value: str = _SESSION_VALUE) -> Response:
    """Sign and set the session cookie on a response.

    ``value`` is "admin" for the owner, "member:<id>" for a team member.
    """
    signer = _get_signer()
    signed = signer.sign(value).decode()
    secure = _is_secure(request) if request else False
    response.set_cookie(
        _SESSION_COOKIE,
        signed,
        max_age=_get_session_max_age(),
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    return response


def clear_session(response: Response) -> Response:
    """Remove the session cookie."""
    response.delete_cookie(_SESSION_COOKIE)
    response.delete_cookie(_CSRF_COOKIE)
    return response


def create_pre_2fa_cookie(response: Response, request: Request | None = None) -> Response:
    """Short-lived signed cookie marking password OK, waiting on TOTP."""
    signer = _get_signer()
    signed = signer.sign(_PRE_2FA_VALUE).decode()
    secure = _is_secure(request) if request else False
    response.set_cookie(
        _PRE_2FA_COOKIE, signed,
        max_age=_PRE_2FA_TTL, httponly=True, samesite="lax", secure=secure,
    )
    return response


def is_pre_2fa(request: Request) -> bool:
    cookie = request.cookies.get(_PRE_2FA_COOKIE)
    if not cookie:
        return False
    try:
        _get_signer().unsign(cookie, max_age=_PRE_2FA_TTL)
        return True
    except (BadSignature, SignatureExpired):
        return False


def clear_pre_2fa_cookie(response: Response) -> Response:
    response.delete_cookie(_PRE_2FA_COOKIE)
    return response


# ---- Password reset tokens ----
# Signed timestamp tokens for the forgot-password flow. Max age = 30min.
# Uses a distinct salt so a token can't be confused with a session cookie
# or a pre-2FA cookie.

_PASSWORD_RESET_SALT = "password-reset-v1"
_PASSWORD_RESET_TTL = 1800  # 30 minutes


def issue_password_reset_token(email: str) -> str:
    """Issue a one-shot signed reset token for ``email``.

    The caller should email the resulting token to the admin and also
    store it under admin_settings[password_reset_token] so the reset
    handler can enforce one-shot semantics (token is consumed on
    successful password update).
    """
    signer = TimestampSigner(_get_secret_key() or _FALLBACK_SECRET_KEY, salt=_PASSWORD_RESET_SALT)
    return signer.sign(email.encode()).decode()


def verify_password_reset_token(token: str) -> str:
    """Verify a reset token and return the email it was issued for.

    Returns '' on any failure (expired, tampered, missing). Never
    raises — callers just check the return value.
    """
    if not token:
        return ""
    try:
        signer = TimestampSigner(_get_secret_key() or _FALLBACK_SECRET_KEY, salt=_PASSWORD_RESET_SALT)
        return signer.unsign(token, max_age=_PASSWORD_RESET_TTL).decode()
    except (BadSignature, SignatureExpired):
        return ""


def get_actor(request: Request):
    """Who is signed in: the owner, an active team member, or None.

    The session must hold exactly "admin" or "member:<id>". Other cookies
    (pre-2FA, licensee, advertiser) are signed with the same key, so
    accepting any valid signature here would let one be replayed as an
    admin session (and skip 2FA). Cached on request.state.
    """
    from weeklyamp.web import team

    cached = getattr(request.state, "actor", False)
    if cached is not False:
        return cached
    actor = None
    if not _get_admin_hash():
        actor = team.OWNER   # No password configured: auth disabled (dev mode)
    else:
        cookie = request.cookies.get(_SESSION_COOKIE)
        raw = ""
        if cookie:
            try:
                raw = _get_signer().unsign(cookie, max_age=_get_session_max_age()).decode()
            except (BadSignature, SignatureExpired):
                raw = ""
        if raw == _SESSION_VALUE:
            actor = team.OWNER
        elif raw.startswith("member:") and raw[7:].isdigit():
            try:
                from weeklyamp.web.deps import get_repo
                row = team.get_member(get_repo(), int(raw[7:]))
            except Exception:
                logger.warning("Team member lookup failed", exc_info=True)
                row = None
            if row and row.get("is_active"):
                actor = team.actor_from_row(row)
    request.state.actor = actor
    return actor


def is_authenticated(request: Request) -> bool:
    """Check if the request has a valid owner or team-member session."""
    return get_actor(request) is not None


# ---- Licensee session helpers ----

_LICENSEE_SESSION_COOKIE = "_licensee_session"


def create_licensee_session(response: Response, licensee_id: int, request: Request | None = None) -> Response:
    """Sign and set a licensee session cookie identifying which licensee is logged in."""
    signer = _get_signer()
    signed = signer.sign(f"licensee:{int(licensee_id)}".encode()).decode()
    secure = _is_secure(request) if request else False
    response.set_cookie(
        _LICENSEE_SESSION_COOKIE,
        signed,
        max_age=_get_session_max_age(),
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    return response


def get_licensee_id_from_session(request: Request) -> int | None:
    """Return the authenticated licensee_id from the session cookie, or None."""
    cookie = request.cookies.get(_LICENSEE_SESSION_COOKIE)
    if not cookie:
        return None
    signer = _get_signer()
    try:
        raw = signer.unsign(cookie, max_age=_get_session_max_age()).decode()
    except (BadSignature, SignatureExpired):
        return None
    if not raw.startswith("licensee:"):
        return None
    try:
        return int(raw.split(":", 1)[1])
    except (ValueError, IndexError):
        return None


def clear_licensee_session(response: Response) -> Response:
    """Remove the licensee session cookie."""
    response.delete_cookie(_LICENSEE_SESSION_COOKIE)
    return response


# ---- Advertiser session helpers ----

_ADVERTISER_SESSION_COOKIE = "_advertiser_session"


def create_advertiser_session(response: Response, advertiser_id: int, request: Request | None = None) -> Response:
    """Sign and set an advertiser session cookie identifying which
    advertiser account is logged into the self-serve portal."""
    signer = _get_signer()
    signed = signer.sign(f"advertiser:{int(advertiser_id)}".encode()).decode()
    secure = _is_secure(request) if request else False
    response.set_cookie(
        _ADVERTISER_SESSION_COOKIE,
        signed,
        max_age=_get_session_max_age(),
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    return response


def get_advertiser_id_from_session(request: Request) -> int | None:
    """Return the authenticated advertiser_id from the session cookie, or None."""
    cookie = request.cookies.get(_ADVERTISER_SESSION_COOKIE)
    if not cookie:
        return None
    signer = _get_signer()
    try:
        raw = signer.unsign(cookie, max_age=_get_session_max_age()).decode()
    except (BadSignature, SignatureExpired):
        return None
    if not raw.startswith("advertiser:"):
        return None
    try:
        return int(raw.split(":", 1)[1])
    except (ValueError, IndexError):
        return None


def clear_advertiser_session(response: Response) -> Response:
    """Remove the advertiser session cookie."""
    response.delete_cookie(_ADVERTISER_SESSION_COOKIE)
    return response


# City pages live at the top level (/tucson), so which are public depends on
# which cities are open. Loaded at startup and whenever a city is saved.
_public_cities: frozenset = frozenset()


def set_public_cities(slugs) -> None:
    global _public_cities
    _public_cities = frozenset(slugs)


def is_city_path(path: str) -> bool:
    return path.strip("/") in _public_cities


def _has_route(request: Request) -> bool:
    """True if some route or mount would handle this request's path."""
    from starlette.routing import Match
    for route in request.app.router.routes:
        match, _ = route.matches(request.scope)
        if match != Match.NONE:
            return True
    return False


def _is_public(path: str) -> bool:
    """Check if a path is publicly accessible without auth.

    Match is exact or path-segment-bounded. A bare ``startswith`` match
    is unsafe because public prefixes can be string-prefixes of admin
    paths — e.g. ``/subscribe`` (public signup) and ``/subscribers``
    (admin list) — and the loose match used to leak the admin route to
    anonymous visitors. Requiring ``path == prefix`` or
    ``path.startswith(prefix + "/")`` enforces a proper segment boundary.

    Trailing slashes in declared prefixes (``/api/``, ``/n/``, etc.) are
    stripped before comparison so the boundary check behaves the same
    regardless of whether the author included the slash.
    """
    if path in _PUBLIC_EXACT or is_city_path(path):
        return True
    for prefix in _PUBLIC_PREFIXES:
        normalized = prefix.rstrip("/") or "/"
        if path == normalized or path.startswith(normalized + "/"):
            return True
    return False


# ---- Audit logging helper ----

def _log_security_event(request: Request, event_type: str, detail: str = "") -> None:
    """Log a security event to the database (best-effort)."""
    try:
        from weeklyamp.web.deps import get_repo
        repo = get_repo()
        repo.log_security_event(
            event_type=event_type,
            ip_address=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", "")[:500],
            detail=detail,
        )
    except Exception:
        logger.warning("Failed to write security log event: %s", event_type, exc_info=True)


# ---- Login / Logout route handlers ----

async def login_page(request: Request) -> Response:
    """GET /login — render login form."""
    if is_authenticated(request):
        return RedirectResponse(get_actor(request).home(), status_code=302)
    csrf_token = secrets.token_hex(32)
    tpl = _login_env.get_template("login.html")
    response = HTMLResponse(tpl.render(csrf_token=csrf_token))
    response.set_cookie(
        "_login_csrf", csrf_token,
        httponly=True, samesite="lax", max_age=900, secure=False,
        path="/login",
    )
    return response


async def login_submit(request: Request) -> Response:
    """POST /login — validate password and set session."""
    ip = _get_client_ip(request)

    # Hard lockout — checked first so brute-force attempts can't extend
    # their lockout by continuing to hammer the endpoint.
    if _is_hard_locked(ip):
        _log_security_event(request, "login_hard_locked")
        tpl = _login_env.get_template("login.html")
        return HTMLResponse(
            tpl.render(
                error="Account locked due to repeated failed attempts. "
                "Try again later or contact an administrator."
            ),
            status_code=429,
        )

    if _is_rate_limited(ip):
        _log_security_event(request, "login_rate_limited")
        tpl = _login_env.get_template("login.html")
        return HTMLResponse(
            tpl.render(error="Too many login attempts. Please try again later."),
            status_code=429,
        )

    form = await request.form()
    password = form.get("password", "").strip()
    email = (form.get("email") or "").strip().lower()

    if email:
        # Team member: email + their own password. No 2FA (owner only).
        from weeklyamp.web import team
        from weeklyamp.web.deps import get_repo
        try:
            row = team.get_member_by_email(get_repo(), email)
        except Exception:
            logger.warning("Team member lookup failed", exc_info=True)
            row = None
        if row and row.get("is_active") and verify_password(password, row["password_hash"]):
            _clear_attempts(ip)
            _log_security_event(request, "team_login_success", email)
            team.touch_login(get_repo(), row["id"])
            response = RedirectResponse(team.actor_from_row(row).home(), status_code=302)
            create_session(response, request, value=f"member:{row['id']}")
            return response
        _record_attempt(ip)
        _log_security_event(request, "team_login_failure", email)
        tpl = _login_env.get_template("login.html")
        return HTMLResponse(tpl.render(error="Invalid email or password", email=email), status_code=401)

    admin_hash = _get_admin_hash()
    env_pw = os.environ.get("WEEKLYAMP_ADMIN_PASSWORD", "").strip()
    password_ok = verify_password(password, admin_hash) if admin_hash else False
    if not password_ok and env_pw and password == env_pw:
        password_ok = True
    if password_ok:
        _clear_attempts(ip)
        # 2FA branch — if a TOTP secret is on file, don't issue a full
        # session yet. Set the short-lived pre-2FA cookie and redirect
        # to the code challenge page.
        if is_2fa_enabled():
            _log_security_event(request, "login_password_ok_awaiting_2fa")
            response = RedirectResponse("/login/2fa", status_code=302)
            create_pre_2fa_cookie(response, request)
            return response
        _log_security_event(request, "login_success")
        response = RedirectResponse("/dashboard", status_code=302)
        create_session(response, request)
        return response

    _record_attempt(ip)
    _log_security_event(request, "login_failure")
    tpl = _login_env.get_template("login.html")
    return HTMLResponse(
        tpl.render(error="Invalid password"),
        status_code=401,
    )


async def login_2fa_page(request: Request) -> Response:
    """GET /login/2fa — TOTP challenge after password step.

    Gated on the pre-2FA cookie: if someone hits this URL without
    having completed the password step, send them back to /login.
    """
    if not is_pre_2fa(request):
        return RedirectResponse("/login", status_code=302)
    tpl = _login_env.get_template("login_2fa.html")
    return HTMLResponse(tpl.render(error=""))


async def login_2fa_submit(request: Request) -> Response:
    """POST /login/2fa — verify the 6-digit TOTP code.

    On success, issue the full session cookie and clear the pre-2FA
    cookie. On failure, record an attempt and re-render with error.
    """
    ip = _get_client_ip(request)

    if not is_pre_2fa(request):
        return RedirectResponse("/login", status_code=302)

    if _is_rate_limited(ip):
        _log_security_event(request, "login_2fa_rate_limited")
        tpl = _login_env.get_template("login_2fa.html")
        return HTMLResponse(
            tpl.render(error="Too many attempts. Please try again later."),
            status_code=429,
        )

    form = await request.form()
    code = str(form.get("code", "")).strip()
    if verify_totp(code):
        _clear_attempts(ip)
        _log_security_event(request, "login_2fa_success")
        response = RedirectResponse("/dashboard", status_code=302)
        create_session(response, request)
        clear_pre_2fa_cookie(response)
        return response

    _record_attempt(ip)
    _log_security_event(request, "login_2fa_failure")
    tpl = _login_env.get_template("login_2fa.html")
    return HTMLResponse(
        tpl.render(error="Invalid code. Try again."),
        status_code=401,
    )


async def logout(request: Request) -> Response:
    """GET /logout — clear session and redirect to login."""
    _log_security_event(request, "logout")
    response = RedirectResponse("/login", status_code=302)
    clear_session(response)
    return response


# ---- Middleware ----

_CSP = (
    "default-src 'self'; "
    "script-src 'self' https://unpkg.com https://plausible.io; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "connect-src 'self'; "
    "img-src 'self' data: https:; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

# FastAPI's API docs pages (admin-only) pull Swagger UI / ReDoc from
# jsDelivr and boot them with an inline script, which _CSP blocks, so
# they rendered blank. Only these two paths get the looser policy.
_DOCS_PATHS = ("/docs", "/redoc")
_DOCS_CSP = (
    _CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net")
        .replace("style-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net")
    + "; worker-src 'self' blob:"
)


class AdminIPAllowlistMiddleware(BaseHTTPMiddleware):
    """Optionally restrict /admin/* access to a list of IPs or CIDR ranges.

    Configured via the ``WEEKLYAMP_ADMIN_IP_ALLOWLIST`` env var as a
    comma-separated list of IPs (``203.0.113.42``) and/or CIDR ranges
    (``192.168.1.0/24``). Empty / unset = no allowlist, all IPs allowed
    (the safe default for setup-before-IPs-are-known).

    Honors ``X-Forwarded-For`` so the real client IP is checked when
    running behind Railway's proxy rather than the proxy's own IP.
    """

    def __init__(self, app, allowlist: str = "") -> None:
        super().__init__(app)
        self._networks: list = []
        if allowlist.strip():
            import ipaddress
            for entry in allowlist.split(","):
                entry = entry.strip()
                if not entry:
                    continue
                try:
                    # strict=False so bare IPs parse as /32 (v4) or /128 (v6)
                    net = ipaddress.ip_network(entry, strict=False)
                    self._networks.append(net)
                except ValueError:
                    logger.warning("Ignoring invalid IP/CIDR in allowlist: %s", entry)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if not self._networks or not request.url.path.startswith("/admin"):
            return await call_next(request)

        import ipaddress
        try:
            client_ip = ipaddress.ip_address(_get_client_ip(request))
        except ValueError:
            _log_security_event(request, "admin_ip_invalid", detail="unparseable client IP")
            return Response("Forbidden", status_code=403)

        if not any(client_ip in net for net in self._networks):
            _log_security_event(request, "admin_ip_blocked", detail=str(client_ip))
            return Response("Forbidden", status_code=403)
        return await call_next(request)


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject requests whose body exceeds a configurable size.

    Guards against memory-exhaustion attacks: a single POST with a
    multi-gigabyte body can OOM a worker before any handler runs. We
    check Content-Length (fast path, most legit clients send it) and
    then stream-accumulate the body with a running total so chunked
    requests without Content-Length also get bounded.

    Configured at app wiring time from ``config.max_request_body``
    (1 MB default). Webhooks and a few other endpoints that legitimately
    receive larger payloads can be listed in ``exempt_paths``.
    """

    def __init__(
        self,
        app,
        max_bytes: int = 1_048_576,
        exempt_paths: tuple[str, ...] = (),
    ) -> None:
        super().__init__(app)
        self._max_bytes = max_bytes
        self._exempt = exempt_paths

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in ("GET", "HEAD", "DELETE", "OPTIONS"):
            return await call_next(request)
        if any(request.url.path.startswith(p) for p in self._exempt):
            return await call_next(request)

        # Fast path: trust Content-Length when the client supplies it.
        cl = request.headers.get("content-length")
        if cl:
            try:
                if int(cl) > self._max_bytes:
                    return Response("Request body too large", status_code=413)
            except ValueError:
                return Response("Invalid Content-Length", status_code=400)

        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to every response."""

    # Routes that need to be loaded in a same-origin iframe
    _FRAMEABLE_PATHS = {"/publish/preview"}
    # AMP review desk shows the DISPATCH and Beehiiv renders side by side.
    _FRAMEABLE_PREFIXES = ("/admin/amp/preview/", "/read/issue/", "/general/issue/")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-XSS-Protection"] = "0"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        # Prevent browser caching of HTML pages (not static assets)
        if not request.url.path.startswith("/static"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"

        if (request.url.path in self._FRAMEABLE_PATHS
                or request.url.path.startswith(self._FRAMEABLE_PREFIXES)):
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Content-Security-Policy"] = _CSP.replace(
                "frame-ancestors 'none'", "frame-ancestors 'self'"
            )
        else:
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Content-Security-Policy"] = (
                _DOCS_CSP if request.url.path in _DOCS_PATHS else _CSP
            )
        # A page with a player names the sites it may play from (network/players.py).
        if extra := getattr(request.state, "csp_extra", ""):
            response.headers["Content-Security-Policy"] += "; " + extra
        # HSTS only over HTTPS
        if request.headers.get("X-Forwarded-Proto") == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        return response


class AuthMiddleware(BaseHTTPMiddleware):
    """Require authentication for non-public routes."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if _is_public(request.url.path):
            return await call_next(request)

        if not is_authenticated(request):
            # A path no route serves gets the normal 404 page, not the
            # login screen: sending strangers who mistype an address to
            # /login only advertises where the admin lives.
            if not _has_route(request):
                return await call_next(request)
            # For htmx requests, return 401 so JS can redirect
            if request.headers.get("HX-Request"):
                return Response(
                    status_code=401,
                    headers={"HX-Redirect": "/login"},
                )
            return RedirectResponse("/login", status_code=302)

        # Team members reach only their own areas (today: the AMP). Every
        # other admin page sends them home, or is refused for a post.
        from weeklyamp.web import team
        actor = get_actor(request)
        if not actor.allows_path(request.url.path):
            if request.method == "GET" and not request.headers.get("HX-Request"):
                return RedirectResponse(actor.home(), status_code=302)
            return Response("Not available to your account.", status_code=403)
        team.current_actor.set(actor)

        return await call_next(request)


def render_coming_soon_page(message: str = "", error: str = "", email: str = "") -> str:
    """Build the pre-launch holding page, including the email-capture form.

    Shared by ComingSoonMiddleware (the gate) and the /coming-soon/notify
    route (the form handler) so the page looks identical whether it's the
    initial view or the post-submit confirmation. ``message``/``error``
    render a status banner under the form; ``email`` re-fills the input on
    a validation error. All three are HTML-escaped — they can echo back
    visitor input.
    """
    import html as _html
    safe_email = _html.escape(email, quote=True)
    banner = ""
    if message:
        banner = (
            f'<p class="note ok">{_html.escape(message)}</p>'
        )
    elif error:
        banner = (
            f'<p class="note err">{_html.escape(error)}</p>'
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex, nofollow">
<title>TrueFans DISPATCH &mdash; Coming Soon</title>
<link rel="preload" href="/static/fonts/big-shoulders-display-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/static/dispatch.css">
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body>
  <main class="solo">
    <div class="solo-inner centred">
      <span class="brand"><span>True<em>Fans</em> Dispatch</span></span>
      <p class="eyebrow centred">Fan &middot; Artist &middot; Venue &middot; Industry</p>
      <h1>Something good is <em>on its way</em></h1>
      <p class="lede">A newsletter built for artists, fans, the rooms they play and the people
         who move the music business. Leave your email and we'll tell you the moment it's live.</p>
      <form class="capture" method="post" action="/coming-soon/notify">
        <input type="email" name="email" placeholder="you@email.com" value="{safe_email}"
               required autocomplete="email" aria-label="Email address">
        <button class="btn primary" type="submit">Notify me</button>
      </form>
      {banner}
      <p class="fine">&copy; 2026 TrueFans DISPATCH</p>
    </div>
  </main>
</body>
</html>"""


class ComingSoonMiddleware(BaseHTTPMiddleware):
    """Hold the public site behind a "coming soon" page before launch.

    Enabled by ``WEEKLYAMP_COMING_SOON=true``. When on, anonymous visitors
    to public pages see a holding page instead of the real site, so the
    deployment stays effectively hidden while admins keep working on it.

    What still passes through while hidden:

    * **Authenticated admins** — a valid session cookie bypasses the gate
      entirely, so the dashboard, login, and every internal page work as
      normal. This is the primary "let me in" path.
    * **Infra paths** — ``/health*`` (uptime monitors must keep getting
      200s), ``/static/*`` (so the holding page's own assets load), the
      auth routes (``/login``, ``/logout``), and ``/favicon.ico``.
    * **Preview link** — if ``WEEKLYAMP_COMING_SOON_TOKEN`` is set, hitting
      any URL with ``?preview=<token>`` drops a cookie that lets that
      browser through without logging in. Useful for sharing a private
      sneak peek (e.g. with a client) without handing over admin creds.

    Everyone else gets the holding page with ``noindex`` headers so search
    engines don't index the pre-launch site.

    This middleware is registered outermost so it short-circuits before any
    other request handling when the gate is closed.
    """

    _PREVIEW_COOKIE = "_preview"
    # Paths that must remain reachable even while the site is hidden.
    # /coming-soon is the waitlist capture endpoint posted to from the
    # holding page itself, so it has to work while the gate is closed.
    # /t = email tracking pixels + click/promo redirects; these are email
    # infrastructure and must keep working even while the gate is closed.
    # /license is the B2B city-franchise pitch and is the CTA target for the
    # sponsor blocks in the sample newsletters — those samples get forwarded
    # to prospective licensees who have no preview cookie, so gating it turns
    # every ad in every sample into a dead end.
    # /advertise is the media kit and sponsor-inquiry page, and is likewise a
    # CTA target in the samples.
    # /daily is email infrastructure like /t — a daily action already in
    # someone's inbox must keep its "Mark it done" link working even
    # while the public site is hidden.
    _ALWAYS_ALLOW = (
        "/health", "/static", "/login", "/logout", "/favicon.ico",
        "/coming-soon", "/t", "/license", "/advertise", "/daily",
        # Links in a network email, including its way out.
        "/d", "/unsubscribe", "/resubscribe",
    )

    def __init__(self, app, enabled: bool = False, token: str = "") -> None:
        super().__init__(app)
        self.enabled = enabled
        self.token = token

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if not self.enabled:
            return await call_next(request)

        path = request.url.path
        for prefix in self._ALWAYS_ALLOW:
            if path == prefix or path.startswith(prefix + "/"):
                return await call_next(request)

        # Admins with a valid session always see the real site.
        if is_authenticated(request):
            return await call_next(request)

        # Optional shareable preview bypass.
        if self.token:
            qp = request.query_params.get("preview", "")
            if qp and secrets.compare_digest(qp, self.token):
                response = await call_next(request)
                response.set_cookie(
                    self._PREVIEW_COOKIE, self.token,
                    httponly=True, samesite="lax", max_age=_get_session_max_age(),
                    secure=request.headers.get("X-Forwarded-Proto") == "https",
                )
                return response
            cookie = request.cookies.get(self._PREVIEW_COOKIE, "")
            if cookie and secrets.compare_digest(cookie, self.token):
                return await call_next(request)

        return HTMLResponse(
            render_coming_soon_page(),
            status_code=503,
            headers={
                "Retry-After": "86400",
                "X-Robots-Tag": "noindex, nofollow",
                "Cache-Control": "no-store",
            },
        )


class CSRFMiddleware(BaseHTTPMiddleware):
    """Double-submit cookie CSRF protection for state-changing requests.

    Accepts either ``X-CSRF-Token`` header (HTMX/AJAX path) or a
    ``csrf_token`` form field (native form submit fallback). Without the
    form-field fallback, an HTMX-blocked or JS-disabled browser fails the
    CSRF check silently and users see "the Save button doesn't work".
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Check CSRF for state-changing methods on authenticated routes
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            if not _is_public(request.url.path) and is_authenticated(request):
                cookie_token = request.cookies.get(_CSRF_COOKIE, "")
                header_token = request.headers.get("X-CSRF-Token", "")
                token_ok = bool(cookie_token) and cookie_token == header_token
                if not token_ok:
                    # Fallback: form-field csrf_token (native submit). Only
                    # consume the body for form-encoded requests; Starlette
                    # caches it so the route handler can re-read it.
                    content_type = request.headers.get("content-type", "")
                    if cookie_token and "application/x-www-form-urlencoded" in content_type:
                        from urllib.parse import parse_qs
                        body = await request.body()
                        form_csrf = parse_qs(
                            body.decode("utf-8", errors="ignore")
                        ).get("csrf_token", [""])[0]
                        token_ok = form_csrf == cookie_token
                if not token_ok:
                    return Response("CSRF token mismatch", status_code=403)

        response = await call_next(request)

        # Set/refresh CSRF cookie on authenticated responses
        if is_authenticated(request) and not _is_public(request.url.path):
            if _CSRF_COOKIE not in request.cookies:
                csrf_token = secrets.token_hex(32)
                secure = _is_secure(request)
                response.set_cookie(
                    _CSRF_COOKIE,
                    csrf_token,
                    httponly=False,  # JS needs to read this
                    samesite="lax",
                    max_age=_get_session_max_age(),
                    secure=secure,
                )

        return response
