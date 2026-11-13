"""Startup check: a service must know which environment it is, hold that environment's secrets, and carry no
leftover from the other one. Run first thing at startup (APP/main.py lifespan); a problem stops the start.

Always on. CITELY_ENV must name where the service runs: dev or prod (deploy/oracle/settings/*.env) get every check;
local (a laptop, the tests, the image check in CI) gets none, and says so explicitly. A missing or unknown name stops
the start, so losing a variable can never switch the checks off, and a deployed app.env (SECRETS_FOR) can't run as
local. In dev and prod the user-protecting switches must be on: the emailed sign-in code, the shared rate-limit
store and a stated access mode.

Messages carry variable NAMES only, never a value. Provider keys are opaque strings, so "this key belongs to prod"
cannot be read from the key itself. The control is the marker SECRETS_FOR=<env> inside each environment's app.env
(a prod file copied onto dev, or the reverse, stops at once), plus scripts/compare-env-secrets.sh on the VM, which proves
dev and prod hold different keys."""
from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

ENVIRONMENTS = ("dev", "prod")
PROD_HOSTS = {"citelyapp.tech", "www.citelyapp.tech"}
DEV_ORIGIN_HOSTS = {"localhost", "127.0.0.1", "dev.citelyapp.tech", "dev-api.citelyapp.tech"}
PROD_ORIGIN_HOSTS = {"citelyapp.tech", "www.citelyapp.tech", "api.citelyapp.tech"}
MIN_SECRET = 32


class ConfigError(RuntimeError):
    """The environment is not fit to start. The message lists variable names, never values."""


def _on(env: Mapping[str, str], name: str) -> bool:
    return str(env.get(name, "")).strip().lower() in ("1", "true", "on", "yes")


def _set(env: Mapping[str, str], name: str) -> bool:
    return bool(str(env.get(name, "")).strip())


def _host(address: str) -> str:
    return (urlsplit(address.strip()).hostname or "").lower()


def _origins(env: Mapping[str, str]) -> list[str]:
    return [o.strip() for o in str(env.get("CORS_ALLOWED_ORIGINS", "")).split(",") if o.strip()]


def problems(env: Mapping[str, str]) -> list[str]:
    name = str(env.get("CITELY_ENV", "")).strip().lower()
    marker = str(env.get("SECRETS_FOR", "")).strip().lower()
    if not name:
        return ["CITELY_ENV is not set (dev, prod or local)"]
    if name == "local":
        return [f"CITELY_ENV is local, but this app.env belongs to {marker} (SECRETS_FOR)"] if marker else []
    if name not in ENVIRONMENTS:
        return ["CITELY_ENV must be dev, prod or local"]
    found: list[str] = []

    if not marker:
        found.append("SECRETS_FOR is not set")
    elif marker != name:
        found.append("SECRETS_FOR does not match CITELY_ENV: this app.env belongs to another environment")

    if str(env.get("LOGIN_EMAIL_CODE", "")).strip().lower() != "on":
        found.append("LOGIN_EMAIL_CODE must be on")
    if not str(env.get("REDIS_STATE_URL", "")).strip().lower().startswith(("redis://", "rediss://")):
        found.append("REDIS_STATE_URL must point at the shared Redis (redis:// or rediss://)")
    if str(env.get("ACCESS_MODE", "")).strip().lower() not in ("review", "open"):
        found.append("ACCESS_MODE must be review or open")

    for var in ("JWT_SECRET_KEY", "APP_PUBLIC_URL", "CORS_ALLOWED_ORIGINS"):
        if not _set(env, var):
            found.append(f"{var} is not set")
    if _set(env, "JWT_SECRET_KEY") and len(str(env["JWT_SECRET_KEY"]).strip()) < MIN_SECRET:
        found.append(f"JWT_SECRET_KEY is too short (at least {MIN_SECRET} characters)")

    if not ((_set(env, "AZURE_OPENAI_API_KEY") and _set(env, "AZURE_OPENAI_ENDPOINT")) or _set(env, "OPENAI_API_KEY")):
        found.append("AZURE_OPENAI_API_KEY and AZURE_OPENAI_ENDPOINT are not set (or OPENAI_API_KEY)")
    if _set(env, "AZURE_OPENAI_ENDPOINT"):
        # The same normalisation the app applies (APP/providers/chat.py, _as_v1_base_url): a trailing /responses is dropped.
        address = str(env["AZURE_OPENAI_ENDPOINT"]).strip().rstrip("/")
        if address.endswith("/responses"):
            address = address[: -len("/responses")]
        if not address.endswith("/openai/v1"):
            found.append("AZURE_OPENAI_ENDPOINT must end with /openai/v1 (the app calls it as is)")
    if str(env.get("EMBEDDING_BACKEND", "")).strip().lower() == "cloudflare":
        for var in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
            if not _set(env, var):
                found.append(f"{var} is not set (EMBEDDING_BACKEND=cloudflare)")
    if str(env.get("LOGIN_EMAIL_CODE", "")).strip().lower() in ("1", "on", "true", "yes"):
        for var in ("ACS_PRIMARY_CONNECTION_STRING", "ACS_SENDER_ADDRESS"):
            if not _set(env, var):
                found.append(f"{var} is not set (LOGIN_EMAIL_CODE=on)")

    public_host = _host(str(env.get("APP_PUBLIC_URL", "")))
    origin_hosts = {_host(o) for o in _origins(env)}
    if name == "prod":
        if _set(env, "DEV_API_KEY"):
            found.append("DEV_API_KEY must not exist in prod")
        if any(o.lower().startswith("http://") or _host(o) in DEV_ORIGIN_HOSTS for o in _origins(env)):
            found.append("CORS_ALLOWED_ORIGINS lists a dev or local origin")
        if _set(env, "APP_PUBLIC_URL") and (public_host not in PROD_HOSTS or not str(env["APP_PUBLIC_URL"]).lower().startswith("https://")):
            found.append("APP_PUBLIC_URL is not the production address")
        if "test" in str(env.get("DATABASE_URL", "")).rsplit("/", 1)[-1].lower():
            found.append("DATABASE_URL points at a test database")
        if _on(env, "ALLOW_BEARER_LOGIN"):
            found.append("ALLOW_BEARER_LOGIN must be off in prod")
    elif name == "dev":
        if not _set(env, "DEV_API_KEY"):
            found.append("DEV_API_KEY is not set (dev must stay locked)")
        if public_host in PROD_HOSTS:
            found.append("APP_PUBLIC_URL is the production address")
        if origin_hosts & PROD_ORIGIN_HOSTS:
            found.append("CORS_ALLOWED_ORIGINS lists the production site")
    return found


def check(env: Mapping[str, str] | None = None) -> None:
    """Stop the start if anything is wrong, naming every variable at once."""
    found = problems(os.environ if env is None else env)
    if found:
        raise ConfigError("Refusing to start, the environment is not set up correctly:\n  - " + "\n  - ".join(found))
