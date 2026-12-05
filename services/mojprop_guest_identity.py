"""MojProp-only guest browser identity for the central commerce checkout.

This module provisions a password-disabled internal Django principal so the
existing mandatory Order.customer FK can remain intact. It does not create a
public account, accept credentials, collect KYC, or authorize payment. Call
resolve_mojprop_guest only behind HTTPS, host validation and CSRF-protected
checkout views. The signed cookie is an opaque browser-session owner token.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from django.conf import settings
from django.core import signing
from django.core.cache import cache, caches
from django.db import IntegrityError, transaction
from django.utils.cache import patch_vary_headers

COOKIE_NAME = "mojprop_guest_owner"
COOKIE_SALT = "mojprop.guest.owner.v1"
COOKIE_MAX_AGE = 30 * 24 * 60 * 60
COOKIE_PATH = "/mojprop-commerce/"
COOKIE_MAX_LENGTH = 512
GUEST_PREFIX = "mojpropguest_"
GUEST_EMAIL_DOMAIN = "@guest.mojprop.top"
ALLOWED_HOSTS = frozenset(("mojprop.top", "www.mojprop.top"))
RATE_LIMIT_PER_HOUR = 20


class MojPropGuestIdentityRejected(ValueError):
    """The browser cannot safely establish or use a MojProp guest identity."""


def _host_is_allowed(request) -> bool:
    if getattr(request, "is_secure", lambda: False)() is not True:
        return False
    try:
        host = request.get_host().split(":", 1)[0].lower().rstrip(".")
    except Exception:
        return False
    if host in ALLOWED_HOSTS:
        return True
    # Match the checkout view's isolated staging rule. This hostname is never
    # accepted merely because it appears in ALLOWED_HOSTS: the deployment
    # environment must explicitly identify itself as staging.
    return (
        host == "staging.zomorodmelal.ir"
        and getattr(settings, "MPW_MOJPROP_DEPLOYMENT_ENV", "") == "staging"
        and host in getattr(settings, "ALLOWED_HOSTS", ())
    )


def _csrf_secret(request) -> str:
    # csrf_protect must already have validated this POST. Django stores the
    # unmasked 32-character CSRF secret on request.META for this purpose.
    value = request.META.get("CSRF_COOKIE", "")
    if (type(value) is not str or len(value) != 32
        or not value.isascii() or not value.isalnum()):
        raise MojPropGuestIdentityRejected(
            "Open the secure MojProp checkout page before continuing"
        )
    return value


def _guest_login_value(request, user_model) -> str:
    secret = _csrf_secret(request)
    digest = hmac.new(
        str(settings.SECRET_KEY).encode("utf-8"),
        ("mojprop:guest:csrf:v1:" + secret).encode("ascii"),
        hashlib.sha256,
    ).hexdigest()[:40]
    value = GUEST_PREFIX + digest
    field_name = str(user_model.USERNAME_FIELD).lower()
    if field_name in ("email", "email_address"):
        value += GUEST_EMAIL_DOMAIN
    field = user_model._meta.get_field(user_model.USERNAME_FIELD)
    if not getattr(field, "unique", False):
        raise MojPropGuestIdentityRejected(
            "The configured account identity field is not unique"
        )
    return value


def _shared_cache_is_verified() -> bool:
    """Require an explicitly verified cache shared by every web worker.

    Django's default LocMemCache is process-local and cannot enforce a global
    guest-creation limit. Only known shared backend implementations are
    accepted, and deployment must explicitly attest that all workers use the
    same backend/namespace. The flag defaults false in project settings.
    """
    if getattr(settings, "MPW_MOJPROP_GUEST_SHARED_CACHE_VERIFIED", False) is not True:
        return False
    try:
        backend = caches["default"]
        backend_type = type(backend)
        allowed = {
            ("django.core.cache.backends.db", "DatabaseCache"),
            ("django.core.cache.backends.redis", "RedisCache"),
            ("django.core.cache.backends.memcached", "PyMemcacheCache"),
            ("django.core.cache.backends.memcached", "PyLibMCCache"),
        }
        return (backend_type.__module__, backend_type.__name__) in allowed
    except Exception:
        return False


def _rate_limit_guest_creation(request) -> None:
    # REMOTE_ADDR is used deliberately; never trust an arbitrary X-Forwarded-For
    # value supplied by a browser. A per-process cache is rejected before use.
    ip = request.META.get("REMOTE_ADDR", "")
    if type(ip) is not str or not ip or len(ip) > 80:
        raise MojPropGuestIdentityRejected("Guest checkout is temporarily unavailable")
    hour = int(time.time() // 3600)
    material = (
        str(settings.SECRET_KEY) + ":mojprop-guest:" + str(hour) + ":" + ip
    ).encode("utf-8")
    key = "mojprop:guest:create:" + hashlib.sha256(material).hexdigest()
    if not _shared_cache_is_verified():
        raise MojPropGuestIdentityRejected(
            "Guest checkout shared rate protection is not configured"
        )
    try:
        if cache.add(key, 1, timeout=3600):
            return
        if cache.incr(key) > RATE_LIMIT_PER_HOUR:
            raise MojPropGuestIdentityRejected(
                "Too many guest checkout attempts; try again later"
            )
    except MojPropGuestIdentityRejected:
        raise
    except Exception as exc:
        raise MojPropGuestIdentityRejected(
            "Guest checkout rate protection is unavailable"
        ) from exc


def _create_or_reuse_guest(request):
    from django.contrib.auth import get_user_model

    _rate_limit_guest_creation(request)
    model = get_user_model()
    field_name = model.USERNAME_FIELD
    lookup = {field_name: _guest_login_value(request, model)}
    manager = model._default_manager
    user = manager.filter(**lookup).first()
    if user is None:
        try:
            with transaction.atomic():
                user = model(**lookup)
                user.set_unusable_password()
                if hasattr(user, "is_active"):
                    user.is_active = True
                if hasattr(user, "is_staff"):
                    user.is_staff = False
                if hasattr(user, "is_superuser"):
                    user.is_superuser = False
                user.save(force_insert=True)
        except IntegrityError:
            # Concurrent first requests for the same CSRF browser secret
            # converge on the one unique internal principal.
            user = manager.filter(**lookup).first()
            if user is None:
                raise MojPropGuestIdentityRejected(
                    "Guest checkout identity could not be created"
                )
    if (getattr(user, "is_active", True) is not True
        or user.has_usable_password()
        or getattr(user, field_name, "").startswith(GUEST_PREFIX) is not True):
        raise MojPropGuestIdentityRejected("Guest checkout identity is unavailable")
    return user


def _read_guest_user(request):
    raw = request.COOKIES.get(COOKIE_NAME, "")
    if type(raw) is not str or not 20 < len(raw) <= COOKIE_MAX_LENGTH:
        return None
    try:
        payload = signing.loads(raw, salt=COOKIE_SALT, max_age=COOKIE_MAX_AGE)
    except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
        return None
    if (type(payload) is not dict or type(payload.get("u")) is not int
        or payload["u"] <= 0 or type(payload.get("n")) is not str
        or not 24 <= len(payload["n"]) <= 128):
        return None

    from django.contrib.auth import get_user_model

    model = get_user_model()
    user = model._default_manager.filter(
        pk=payload["u"], is_active=True,
    ).first()
    if user is None or user.has_usable_password():
        return None
    login_value = str(getattr(user, model.USERNAME_FIELD, ""))
    if not login_value.startswith(GUEST_PREFIX):
        return None
    if model.USERNAME_FIELD.lower() in ("email", "email_address"):
        if not login_value.endswith(GUEST_EMAIL_DOMAIN):
            return None
    return user


def resolve_mojprop_guest(request, *, create: bool = False):
    """Return (owner, new_cookie_token); never accepts a browser-supplied user ID.

    Existing authenticated buyers remain compatible with the legacy path.
    Anonymous buyers must have a valid MojProp cookie, or set create=True on a
    CSRF-protected first checkout POST. An invalid existing cookie is rejected
    rather than silently replaced, to avoid hiding access to an older purchase.
    """
    if not _host_is_allowed(request):
        raise MojPropGuestIdentityRejected("Secure MojProp domain required")

    current = getattr(request, "user", None)
    if (current is not None
        and getattr(current, "is_authenticated", False)
        and getattr(current, "is_active", False) is True):
        return current, None

    raw_cookie = request.COOKIES.get(COOKIE_NAME)
    user = _read_guest_user(request)
    if user is not None:
        return user, None
    if raw_cookie:
        raise MojPropGuestIdentityRejected(
            "This browser purchase session is invalid or expired"
        )
    if not create:
        raise MojPropGuestIdentityRejected(
            "The original MojProp purchase browser session is required"
        )

    user = _create_or_reuse_guest(request)
    token = signing.dumps(
        {"u": int(user.pk), "n": secrets.token_urlsafe(24)},
        salt=COOKIE_SALT,
    )
    if len(token) > COOKIE_MAX_LENGTH:
        raise MojPropGuestIdentityRejected("Guest purchase session could not be issued")
    return user, token


def install_mojprop_guest_cookie(response, token=None):
    """Apply private response headers and set a host-only secure owner cookie."""
    patch_vary_headers(response, ("Cookie",))
    if token:
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=COOKIE_MAX_AGE,
            path=COOKIE_PATH,
            secure=True,
            httponly=True,
            samesite="Lax",
        )
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["Referrer-Policy"] = "same-origin"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
