"""Dedicated MojProp Passenger bootstrap.

This entrypoint must run only under MojProp's own Python 3.11 virtualenv.
It deliberately does not import site-packages from Saeit, staging, or any
other application's virtualenv.
"""
from __future__ import annotations

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# Load only this app's environment before Django initializes.
env_path = os.path.join(BASE_DIR, ".env")
if os.path.exists(env_path):
    with open(env_path, encoding="utf-8", errors="replace") as env_file:
        for raw in env_file:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if (value.startswith('"') and value.endswith('"')) or (
                value.startswith("'") and value.endswith("'")
            ):
                value = value[1:-1]
            if key:
                if key.startswith("MPW_MOJPROP_"):
                    # MojProp release flags must follow this app's .env,
                    # not a stale Passenger parent environment.
                    os.environ[key] = value
                else:
                    os.environ.setdefault(key, value)

# This Passenger application serves only the MojProp domains. Replace any
# inherited or .env host/origin lists; do not merge other applications' hosts.
_PUBLIC_HOSTS = ("mojprop.top", "www.mojprop.top")
_PUBLIC_ORIGINS = tuple(f"https://{host}" for host in _PUBLIC_HOSTS)
os.environ["ALLOWED_HOSTS"] = ",".join(_PUBLIC_HOSTS)
os.environ["DJANGO_ALLOWED_HOSTS"] = ",".join(_PUBLIC_HOSTS)
os.environ["CSRF_TRUSTED_ORIGINS"] = ",".join(_PUBLIC_ORIGINS)
os.environ["DJANGO_CSRF_TRUSTED_ORIGINS"] = ",".join(_PUBLIC_ORIGINS)

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"

# Passenger's configured interpreter must be MojProp's dedicated Python 3.11
# virtualenv. Python adds that interpreter's own site-packages automatically.
# Never inject Saeit, Saeit-staging, or another app's site-packages here.
from config.wsgi import application  # noqa: E402
