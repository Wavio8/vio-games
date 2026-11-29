import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from math import ceil
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, StringConstraints

from .mail import MailDeliveryError, send_code
from .settings import get_settings

ACCESS_COOKIE = "arcade_access"
REFRESH_COOKIE = "arcade_refresh"
REFRESH_PATH = "/api/auth"
logger = logging.getLogger(__name__)


def same_origin(request: Request) -> None:
    if request.headers.get("origin") != get_settings().public_origin:
        raise HTTPException(403, "Запрос должен исходить со страницы Vio Games.")


def client_ip(request: Request) -> str:
    address = request.client.host if request.client else ""
    if request.app.state.on_render:
        # Render's public ingress overwrites this Cloudflare header.
        address = request.headers.get("cf-connecting-ip") or address
    try:
        return ip_address(address).compressed
    except ValueError:
        return "unknown"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def secret_digest(value: str) -> str:
    key = get_settings().app_secret.get_secret_value().encode()
    return hmac.new(key, value.encode(), "sha256").hexdigest()


def otp_digest(request_id, email: str, code: str) -> str:
    return secret_digest(f"otp:{request_id}:{email}:{code}")


def take_rate_slot(conn, scope, subject, limit, window, now) -> None:
    row = conn.execute(
        """
        INSERT INTO arcade_rate_limits AS limits (scope, subject, window_start, hits)
        VALUES (%s, %s, %s, 1)
        ON CONFLICT (scope, subject) DO UPDATE SET
          window_start = CASE WHEN limits.window_start <= %s THEN EXCLUDED.window_start ELSE limits.window_start END,
          hits = CASE WHEN limits.window_start <= %s THEN 1 ELSE limits.hits + 1 END
        RETURNING window_start, hits
        """,
        (scope, subject, now, now - window, now - window),
    ).fetchone()
    if row["hits"] > limit:
        rate_limited(row["window_start"] + window - now)


def rate_limited(wait: timedelta) -> None:
    seconds = max(1, ceil(wait.total_seconds()))
    raise HTTPException(429, "Слишком много запросов кода.", headers={"Retry-After": str(seconds)})


def access_user(request: Request, *, allow_previous: bool = False):
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        return None
    with request.app.state.pool.connection() as conn:
        return conn.execute(
            """
            SELECT users.email, sessions.access_expires_at, sessions.refresh_expires_at
            FROM arcade_sessions sessions JOIN arcade_users users ON users.id = sessions.user_id
            WHERE sessions.refresh_expires_at > now() AND (
                (sessions.access_digest = %(token)s AND sessions.access_expires_at > now())
                OR (%(allow_previous)s AND sessions.previous_access_digest = %(token)s
                    AND sessions.previous_access_expires_at > now())
            )
            """,
            {"token": digest(token), "allow_previous": allow_previous},
        ).fetchone()


def session_info(email: str, expiry: datetime, refresh_expiry: datetime) -> dict:
    return {
        "email": email,
        "access_expires_in": max(0, ceil((expiry - datetime.now(UTC)).total_seconds())),
        "can_refresh": expiry < refresh_expiry,
    }


def set_session_cookies(response: Response, access, refresh, access_expiry, refresh_expiry) -> None:
    options = {"secure": get_settings().production, "httponly": True, "samesite": "strict"}
    now = datetime.now(UTC)
    response.set_cookie(
        ACCESS_COOKIE, access, max_age=max(0, ceil((access_expiry - now).total_seconds())), **options,
    )
    response.set_cookie(
        REFRESH_COOKIE, refresh, max_age=max(0, ceil((refresh_expiry - now).total_seconds())),
        path=REFRESH_PATH, **options,
    )


class CodeRequest(BaseModel):
    email: EmailStr


class CodeVerification(CodeRequest):
    code: Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]


router = APIRouter(prefix=REFRESH_PATH)
origin_required = [Depends(same_origin)]


@router.post("/request-code", status_code=202, dependencies=origin_required)
def request_code(data: CodeRequest, request: Request):
    settings = get_settings()
    email = data.email.lower()
    request_id = uuid4()
    code = f"{secrets.randbelow(1_000_000):06d}"
    cooldown = timedelta(seconds=settings.otp_cooldown_seconds)
    now = datetime.now(UTC)
    with request.app.state.pool.connection() as conn:
        hour = timedelta(hours=1)
        take_rate_slot(conn, "email", secret_digest(f"email:{email}"), settings.mail_per_email_hour, hour, now)
        previous = conn.execute(
            "SELECT requested_at FROM arcade_email_codes WHERE email = %s FOR UPDATE", (email,),
        ).fetchone()
        if previous and previous["requested_at"] + cooldown > now:
            rate_limited(previous["requested_at"] + cooldown - now)
        take_rate_slot(
            conn, "ip", secret_digest(f"ip:{client_ip(request)}"), settings.mail_per_ip_hour, hour, now,
        )
        take_rate_slot(conn, "global", "-", settings.mail_per_day, timedelta(days=1), now)
        conn.execute(
            """
            INSERT INTO arcade_email_codes
                (email, request_id, code_digest, requested_at, expires_at, attempts_left)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (email) DO UPDATE SET
              request_id = EXCLUDED.request_id, code_digest = EXCLUDED.code_digest,
              requested_at = EXCLUDED.requested_at, expires_at = EXCLUDED.expires_at,
              attempts_left = EXCLUDED.attempts_left, consumed_at = NULL
            """,
            (
                email, request_id, otp_digest(request_id, email, code), now,
                now + timedelta(seconds=settings.otp_ttl_seconds), settings.otp_attempts,
            ),
        )
    try:
        send_code(settings, email, code)
    except MailDeliveryError as error:
        logger.warning("Mail delivery failed (%s): %s", settings.mail_backend, error)
        with request.app.state.pool.connection() as conn:
            conn.execute(
                "UPDATE arcade_email_codes SET expires_at = requested_at WHERE email = %s AND request_id = %s",
                (email, request_id),
            )
        raise HTTPException(
            503, "Почтовый сервис временно недоступен.",
            headers={"Retry-After": str(settings.otp_cooldown_seconds)},
        ) from None
    return {"expires_in": settings.otp_ttl_seconds, "retry_after": settings.otp_cooldown_seconds}


@router.post("/verify-code", dependencies=origin_required)
def verify_code(data: CodeVerification, request: Request, response: Response):
    settings = get_settings()
    email = data.email.lower()
    with request.app.state.pool.connection() as conn:
        row = conn.execute(
            """
            SELECT request_id, code_digest, expires_at, attempts_left, consumed_at
            FROM arcade_email_codes WHERE email = %s FOR UPDATE
            """, (email,),
        ).fetchone()
        now = datetime.now(UTC)
        if not row or row["consumed_at"] or row["expires_at"] <= now or not row["attempts_left"]:
            raise HTTPException(400, "Код недействителен. Запросите новый код.")
        valid = hmac.compare_digest(row["code_digest"], otp_digest(row["request_id"], email, data.code))
        if valid:
            user = conn.execute(
                """
                INSERT INTO arcade_users (email) VALUES (%s)
                ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email RETURNING id
                """, (email,),
            ).fetchone()
            access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            access_expiry = now + timedelta(seconds=settings.access_ttl_seconds)
            refresh_expiry = now + timedelta(days=settings.refresh_ttl_days)
            conn.execute(
                """
                INSERT INTO arcade_sessions
                    (user_id, access_digest, access_expires_at, refresh_digest, refresh_expires_at)
                VALUES (%s, %s, %s, %s, %s)
                """, (user["id"], digest(access), access_expiry, digest(refresh), refresh_expiry),
            )
            conn.execute("UPDATE arcade_email_codes SET consumed_at = %s WHERE email = %s", (now, email))
        else:
            conn.execute("UPDATE arcade_email_codes SET attempts_left = attempts_left - 1 WHERE email = %s", (email,))
    if not valid:
        if row["attempts_left"] == 1:
            raise HTTPException(400, "Попытки исчерпаны. Запросите новый код.")
        raise HTTPException(400, f"Неверный код. Осталось попыток: {row['attempts_left'] - 1}.")
    set_session_cookies(response, access, refresh, access_expiry, refresh_expiry)
    return session_info(email, access_expiry, refresh_expiry)


@router.get("/session")
def session(request: Request):
    user = access_user(request)
    if not user:
        raise HTTPException(401, "Требуется вход.")
    return session_info(user["email"], user["access_expires_at"], user["refresh_expires_at"])


@router.post("/refresh", dependencies=origin_required)
def refresh_session(request: Request, response: Response):
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(401, "Сессия завершена. Войдите снова.")
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    settings = get_settings()
    with request.app.state.pool.connection() as conn:
        row = conn.execute(
            """
            UPDATE arcade_sessions AS sessions SET
              previous_access_digest = sessions.access_digest,
              previous_access_expires_at = LEAST(sessions.access_expires_at, clock_timestamp() + interval '30 seconds'),
              access_digest = %s,
              access_expires_at = LEAST(clock_timestamp() + make_interval(secs => %s), sessions.refresh_expires_at),
              refresh_digest = %s
            FROM arcade_users AS users
            WHERE sessions.refresh_digest = %s AND sessions.refresh_expires_at > clock_timestamp()
              AND users.id = sessions.user_id
            RETURNING users.email, sessions.refresh_expires_at, sessions.access_expires_at
            """, (digest(access), settings.access_ttl_seconds, digest(refresh), digest(token)),
        ).fetchone()
    if not row:
        raise HTTPException(401, "Сессия завершена. Войдите снова.")
    set_session_cookies(response, access, refresh, row["access_expires_at"], row["refresh_expires_at"])
    return session_info(row["email"], row["access_expires_at"], row["refresh_expires_at"])


@router.post("/logout", status_code=204, dependencies=origin_required)
def logout(request: Request, response: Response):
    access = request.cookies.get(ACCESS_COOKIE)
    refresh = request.cookies.get(REFRESH_COOKIE)
    if access or refresh:
        with request.app.state.pool.connection() as conn:
            conn.execute(
                """
                DELETE FROM arcade_sessions
                WHERE access_digest = %(access)s OR refresh_digest = %(refresh)s
                   OR (previous_access_digest = %(access)s AND previous_access_expires_at > now())
                """,
                {"access": digest(access) if access else None, "refresh": digest(refresh) if refresh else None},
            )
    options = {"secure": get_settings().production, "httponly": True, "samesite": "strict"}
    response.delete_cookie(ACCESS_COOKIE, **options)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH, **options)
