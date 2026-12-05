from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import signing
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings

from services.mojprop_guest_identity import (
    COOKIE_MAX_AGE,
    COOKIE_NAME,
    COOKIE_PATH,
    COOKIE_SALT,
    GUEST_PREFIX,
    MojPropGuestIdentityRejected,
    _guest_login_value,
    _read_guest_user,
    install_mojprop_guest_cookie,
    resolve_mojprop_guest,
)


@override_settings(ALLOWED_HOSTS=["mojprop.top", "www.mojprop.top"])
class MojPropGuestIdentityTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def _request(self, host="mojprop.top", secure=True):
        request = self.factory.post(
            "/mojprop-commerce/orders/",
            data="{}",
            content_type="application/json",
            secure=secure,
            HTTP_HOST=host,
            REMOTE_ADDR="192.0.2.10",
        )
        request.META["CSRF_COOKIE"] = "A" * 32
        return request

    def test_guest_identity_is_limited_to_secure_mojprop_hosts(self):
        from services.mojprop_guest_identity import _host_is_allowed

        self.assertTrue(_host_is_allowed(self._request("mojprop.top", True)))
        self.assertTrue(_host_is_allowed(self._request("www.mojprop.top", True)))
        self.assertFalse(_host_is_allowed(self._request("mojplaywin.com", True)))
        self.assertFalse(_host_is_allowed(self._request("mojprop.top", False)))
        self.assertFalse(_host_is_allowed(self._request("evilmojprop.top", True)))

    def test_staging_host_requires_explicit_staging_environment_and_allowlist(self):
        from services.mojprop_guest_identity import _host_is_allowed

        request = self._request("staging.zomorodmelal.ir", True)
        self.assertFalse(_host_is_allowed(request))
        with override_settings(
            MPW_MOJPROP_DEPLOYMENT_ENV="staging",
            ALLOWED_HOSTS=["staging.zomorodmelal.ir"],
        ):
            self.assertTrue(_host_is_allowed(request))
        with override_settings(
            MPW_MOJPROP_DEPLOYMENT_ENV="production",
            ALLOWED_HOSTS=["staging.zomorodmelal.ir"],
        ):
            self.assertFalse(_host_is_allowed(request))

    def test_guest_login_is_derived_and_domain_separated_from_csrf_secret(self):
        model = get_user_model()
        first = self._request()
        second = self._request()
        second.META["CSRF_COOKIE"] = "B" * 32

        value_a = _guest_login_value(first, model)
        value_b = _guest_login_value(second, model)

        self.assertTrue(value_a.startswith(GUEST_PREFIX))
        self.assertNotEqual(value_a, value_b)
        self.assertNotIn("A" * 32, value_a)
        if model.USERNAME_FIELD.lower() in ("email", "email_address"):
            self.assertTrue(value_a.endswith("@guest.mojprop.top"))

    def test_missing_csrf_secret_is_rejected(self):
        request = self._request()
        request.META.pop("CSRF_COOKIE")
        with self.assertRaises(MojPropGuestIdentityRejected):
            _guest_login_value(request, get_user_model())

    def test_guest_creation_rejects_process_local_cache_even_when_flag_is_true(self):
        from services.mojprop_guest_identity import _shared_cache_is_verified

        with override_settings(MPW_MOJPROP_GUEST_SHARED_CACHE_VERIFIED=True):
            self.assertFalse(_shared_cache_is_verified())

    def test_guest_creation_rejects_non_atomic_database_cache_even_when_flag_is_true(self):
        from services.mojprop_guest_identity import _shared_cache_is_verified

        with override_settings(
            MPW_MOJPROP_GUEST_SHARED_CACHE_VERIFIED=True,
            CACHES={"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "mojprop-test-cache"}},
        ):
            self.assertFalse(_shared_cache_is_verified())

    def test_create_and_reuse_guest_principal_with_signed_browser_cookie(self):
        request = self._request()
        with patch("services.mojprop_guest_identity._shared_cache_is_verified", return_value=True), patch("services.mojprop_guest_identity.cache.add", return_value=True):
            user, token = resolve_mojprop_guest(request, create=True)

        self.assertTrue(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertTrue(str(getattr(user, get_user_model().USERNAME_FIELD)).startswith(GUEST_PREFIX))
        payload = signing.loads(token, salt=COOKIE_SALT, max_age=COOKIE_MAX_AGE)
        self.assertEqual(payload["u"], user.pk)

        followup = self._request()
        followup.COOKIES[COOKIE_NAME] = token
        resolved, replacement = resolve_mojprop_guest(followup, create=False)
        self.assertEqual(resolved.pk, user.pk)
        self.assertIsNone(replacement)

    def test_invalid_existing_cookie_is_not_silently_replaced(self):
        request = self._request()
        request.COOKIES[COOKIE_NAME] = "tampered-cookie"
        with patch("services.mojprop_guest_identity._shared_cache_is_verified", return_value=True), patch("services.mojprop_guest_identity.cache.add", return_value=True):
            with self.assertRaises(MojPropGuestIdentityRejected):
                resolve_mojprop_guest(request, create=True)

    def test_cookie_owner_must_be_password_disabled_guest_principal(self):
        model = get_user_model()
        identity = (
            "ordinary-mojprop-test-user@customer.example"
            if model.USERNAME_FIELD.lower() in ("email", "email_address")
            else "ordinary-mojprop-test-user"
        )
        user = model.objects.create_user(
            **{model.USERNAME_FIELD: identity},
            password="not-a-guest-password",
        )
        token = signing.dumps(
            {"u": user.pk, "n": "N" * 32},
            salt=COOKIE_SALT,
        )
        request = self._request()
        request.COOKIES[COOKIE_NAME] = token
        self.assertIsNone(_read_guest_user(request))

    def test_cookie_is_secure_http_only_host_only_and_private(self):
        response = install_mojprop_guest_cookie(HttpResponse("ok"), "signed-token")
        cookie = response.cookies[COOKIE_NAME]

        self.assertEqual(cookie["path"], COOKIE_PATH)
        self.assertEqual(int(cookie["max-age"]), COOKIE_MAX_AGE)
        self.assertTrue(cookie["secure"])
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["domain"], "")
        self.assertEqual(response["Cache-Control"], "private, no-store, max-age=0")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertIn("Cookie", response.get("Vary", ""))

    def test_guest_creation_fails_closed_when_rate_limit_cache_is_unavailable(self):
        request = self._request()
        with patch("services.mojprop_guest_identity._shared_cache_is_verified", return_value=True), patch(
            "services.mojprop_guest_identity.cache.add",
            side_effect=RuntimeError("cache unavailable"),
        ):
            with self.assertRaises(MojPropGuestIdentityRejected):
                resolve_mojprop_guest(request, create=True)
