#!/usr/bin/env python3
"""GitHub App user OAuth bootstrap for Copilot-capable ghu_ tokens."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ci._token_resolver import TokenResolutionError  # noqa: E402

API_ROOT = "https://api.github.com"


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_app_id() -> str:
    for name in ("GITHUB_APP_ID", "_GITHUB_APP_ID"):
        value = os.environ.get(name, "").strip()
        if value.isdecimal():
            return value
    return ""


def resolve_client_id() -> str:
    for name in ("GITHUB_APP_CLIENT_ID", "_GITHUB_APP_CLIENT_ID"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    credentials = ROOT / ".codex" / "github_app" / "app_credentials.json"
    if credentials.is_file():
        try:
            payload = json.loads(credentials.read_text(encoding="utf-8"))
            value = str(payload.get("client_id", "")).strip()
            if value:
                return value
        except (OSError, json.JSONDecodeError):
            return ""
    return ""


def resolve_client_secret() -> str:
    for name in ("GITHUB_APP_CLIENT_SECRET", "_GITHUB_APP_CLIENT_SECRET"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def resolve_private_key() -> tuple[str, str]:
    for name in (
        "GITHUB_APP_PRIVATE_KEY_PEM",
        "GITHUB_APP_PRIVATE_KEY",
        "_GITHUB_APP_PRIVATE_KEY_PEM",
        "_GITHUB_APP_PRIVATE_KEY",
    ):
        value = os.environ.get(name, "").strip()
        if value.startswith("-----BEGIN"):
            return value, name
    path = Path(os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH", "") or "")
    if not path.is_absolute():
        path = Path.home() / ".config" / "codex" / "github-app.pem"
    if path.is_file():
        value = path.read_text(encoding="utf-8").strip()
        if value.startswith("-----BEGIN"):
            return value, str(path)
    return "", ""


def app_jwt(app_id: str, private_key: str) -> str:
    try:
        import jwt
    except ImportError as exc:
        raise RuntimeError("PyJWT is not installed") from exc
    now = int(time.time())
    return jwt.encode(
        {"iat": now - 60, "exp": now + 540, "iss": app_id},
        private_key,
        algorithm="RS256",
    )


def api_json(
    method: str, url: str, token: str = "", body: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    data = None
    headers = {"Accept": "application/json", "X-GitHub-Api-Version": "2026-03-10"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data = urllib.parse.urlencode(body).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return response.status, payload if isinstance(payload, dict) else {}
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code, {"error_type": "http_error"}
    except (OSError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
        return 0, {"error_type": "transport_error"}


def get_app_metadata() -> dict[str, str]:
    app_id = resolve_app_id()
    private_key, _ = resolve_private_key()
    if not app_id or not private_key:
        return {}
    try:
        jwt_token = app_jwt(app_id, private_key)
    except RuntimeError:
        return {}
    status, payload = api_json("GET", API_ROOT + "/app", jwt_token)
    if status != 200:
        return {}
    return {
        "app_id": str(payload.get("id", "")),
        "client_id": str(payload.get("client_id", "")),
        "slug": str(payload.get("slug", "")),
    }


def runtime_dir() -> Path:
    path = Path.home() / ".copilot" / "oauth"
    try:
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o700)
    except OSError as exc:
        raise RuntimeError(f"secure OAuth runtime directory unavailable: {exc}") from exc
    return path


def write_mode_600(path: Path, payload: dict[str, Any]) -> None:
    fd = -1
    temporary = ""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.chmod(0o700)
        fd, temporary = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write(json.dumps(payload, sort_keys=True))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError("oauth_secure_write_failed") from exc
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                # Closing the descriptor is best-effort; cleanup must not mask the primary error.
                pass
        if temporary:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                # The temporary may already have been moved by os.replace.
                pass
            except OSError:
                # Unlink failures are non-fatal and must not override the primary write result.
                pass


def read_mode_600(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def status_report() -> dict[str, Any]:
    metadata = get_app_metadata()
    client_id = resolve_client_id() or metadata.get("client_id", "")
    private_key, private_key_source = resolve_private_key()
    state = read_mode_600(runtime_dir() / "device-state.json")
    tokens = read_mode_600(runtime_dir() / "user-tokens.json")
    local_refresh_token = str(tokens.get("refresh_token", "") or "")
    env_refresh_token = str(os.environ.get("GITHUB_APP_USER_REFRESH_TOKEN", "") or "").strip()
    refresh_token = local_refresh_token or env_refresh_token
    refresh_source = (
        "local" if local_refresh_token else ("codespaces_secret" if env_refresh_token else "none")
    )
    local_access_token = str(tokens.get("access_token", "") or "")
    env_access_token = str(os.environ.get("GITHUB_APP_USER_ACCESS_TOKEN", "") or "").strip()
    access_token = local_access_token or env_access_token
    access_source = (
        "local" if local_access_token else ("codespaces_secret" if env_access_token else "none")
    )
    access_expires_at = str(tokens.get("access_expires_at", "") or "")
    access_valid = bool(access_expires_at and access_expires_at > utc_timestamp())
    return {
        "ok": True,
        "app_id": bool(resolve_app_id()),
        "client_id": bool(client_id),
        "client_secret": bool(resolve_client_secret()),
        "private_key": bool(private_key),
        "private_key_source_type": "environment_or_file" if private_key_source else "none",
        "device_flow_state": bool(state),
        "user_token_present": bool(access_token),
        "user_refresh_token_present": bool(refresh_token),
        "access_token_present": bool(access_token),
        "refresh_token_present": bool(refresh_token),
        "access_token_source": access_source,
        "refresh_token_source": refresh_source,
        "access_token_valid": access_valid,
        "app_metadata": {key: bool(value) for key, value in metadata.items()},
    }


def device_start() -> dict[str, Any]:
    client_id = resolve_client_id()
    if not client_id:
        metadata = get_app_metadata()
        client_id = metadata.get("client_id", "")
    if not client_id:
        return {"ok": False, "error": "github_app_client_id_unavailable"}

    status, payload = api_json(
        "POST",
        "https://github.com/login/device/code",
        body={"client_id": client_id},
    )
    if status != 200:
        return {"ok": False, "error": "device_code_request_failed", "status": status}

    device_code = str(payload.get("device_code", ""))
    user_code = str(payload.get("user_code", ""))
    verification_uri = str(
        payload.get("verification_uri", payload.get("verification_uri_complete", ""))
    )
    expires_in = int(payload.get("expires_in", 900) or 900)
    interval = int(payload.get("interval", 5) or 5)
    if not device_code or not user_code:
        return {"ok": False, "error": "device_code_response_incomplete"}

    state = {
        "device_code": device_code,
        "interval": interval,
        "expires_at_epoch": int(time.time()) + expires_in,
        "started_at": utc_timestamp(),
    }
    try:
        write_mode_600(runtime_dir() / "device-state.json", state)
    except (OSError, RuntimeError) as exc:
        return {"ok": False, "error": "oauth_secure_write_failed", "reason": str(exc)}
    return {
        "ok": True,
        "verification_uri": verification_uri,
        "user_code": user_code,
        "expires_in": expires_in,
        "interval": interval,
    }


def device_poll(sync_codespaces: bool = False) -> dict[str, Any]:
    client_id = resolve_client_id()
    client_secret = resolve_client_secret()
    if not client_id:
        metadata = get_app_metadata()
        client_id = metadata.get("client_id", "")
    if not client_id:
        return {"ok": False, "error": "github_app_client_id_unavailable"}

    state = read_mode_600(runtime_dir() / "device-state.json")
    device_code = str(state.get("device_code", ""))
    if not device_code:
        return {"ok": False, "error": "device_state_missing"}
    if int(state.get("expires_at_epoch", 0) or 0) <= int(time.time()):
        return {"ok": False, "error": "device_code_expired"}

    body: dict[str, str] = {
        "client_id": client_id,
        "device_code": device_code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
    }
    if client_secret:
        body["client_secret"] = client_secret

    status, payload = api_json("POST", "https://github.com/login/oauth/access_token", body=body)
    if status != 200:
        return {"ok": False, "error": "device_poll_failed", "status": status}

    error = str(payload.get("error", ""))
    if error:
        return {"ok": False, "error": error}

    access_token = str(payload.get("access_token", ""))
    refresh_token = str(payload.get("refresh_token", ""))
    if not access_token:
        return {"ok": False, "error": "access_token_missing"}

    expires_in = int(payload.get("expires_in", 28800) or 28800)
    expires_at = datetime.now(timezone.utc).timestamp() + expires_in
    tokens = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "access_expires_at_epoch": int(expires_at),
        "access_expires_at": datetime.fromtimestamp(expires_at, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "updated_at": utc_timestamp(),
    }
    try:
        write_mode_600(runtime_dir() / "user-tokens.json", tokens)
    except (OSError, RuntimeError) as exc:
        return {"ok": False, "error": "oauth_secure_write_failed", "reason": str(exc)}

    result: dict[str, Any] = {
        "ok": True,
        "access_token_expiring": expires_in > 0,
        "refresh_token_present": bool(refresh_token),
        "synced_codespaces": False,
    }

    if sync_codespaces:
        try:
            from scripts.ci._token_resolver import resolve_credential
            from scripts.ci.codespace_auth_bootstrap import set_codespace_secret

            repository = os.environ.get("GITHUB_REPOSITORY", "Aries-Serpent/_codex_")
            owner, repo = repository.split("/", 1)
            resolution = resolve_credential("repo_variable_write", repository=repository)
            status_repo, repo_payload = api_json(
                "GET",
                API_ROOT + f"/repos/{owner}/{repo}",
                resolution.token,
            )
            repo_id = int(repo_payload.get("id", 0) or 0)
            if status_repo == 200 and repo_id:
                access_synced, _ = set_codespace_secret(
                    resolution.token, repo_id, "GITHUB_APP_USER_ACCESS_TOKEN", access_token
                )
                refresh_synced = True
                if refresh_token:
                    refresh_synced, _ = set_codespace_secret(
                        resolution.token,
                        repo_id,
                        "GITHUB_APP_USER_REFRESH_TOKEN",
                        refresh_token,
                    )
                result["synced_codespaces"] = access_synced and refresh_synced
        except (ImportError, OSError, RuntimeError, TokenResolutionError, KeyError, ValueError):
            result["synced_codespaces"] = False

    return result


def refresh_user_token(sync_codespaces: bool = False) -> dict[str, Any]:
    runtime = runtime_dir()
    tokens = read_mode_600(runtime / "user-tokens.json")
    refresh_token = str(tokens.get("refresh_token", "") or "").strip()
    refresh_source = "local" if refresh_token else "none"
    if not refresh_token:
        refresh_token = str(os.environ.get("GITHUB_APP_USER_REFRESH_TOKEN", "") or "").strip()
        refresh_source = "codespaces_secret" if refresh_token else "none"
    if not refresh_token:
        return {"ok": False, "error": "refresh_token_missing"}

    client_id = resolve_client_id()
    if not client_id:
        metadata = get_app_metadata()
        client_id = metadata.get("client_id", "")
    if not client_id:
        return {"ok": False, "error": "github_app_client_id_unavailable"}

    body: dict[str, str] = {
        "client_id": client_id,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    client_secret = resolve_client_secret()
    if client_secret:
        body["client_secret"] = client_secret

    status, payload = api_json("POST", "https://github.com/login/oauth/access_token", body=body)
    if status != 200:
        return {"ok": False, "error": "refresh_request_failed", "status": status}

    error = str(payload.get("error", "") or "")
    if error:
        return {"ok": False, "error": error}

    access_token = str(payload.get("access_token", "") or "")
    if not access_token:
        return {"ok": False, "error": "access_token_missing"}

    rotated_refresh_token = str(payload.get("refresh_token", "") or refresh_token)
    expires_in = int(payload.get("expires_in", 28800) or 28800)
    expires_at = datetime.now(timezone.utc).timestamp() + expires_in
    updated = {
        "access_token": access_token,
        "refresh_token": rotated_refresh_token,
        "access_expires_at_epoch": int(expires_at),
        "access_expires_at": datetime.fromtimestamp(expires_at, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "updated_at": utc_timestamp(),
    }
    try:
        write_mode_600(runtime / "user-tokens.json", updated)
    except (OSError, RuntimeError) as exc:
        return {"ok": False, "error": "oauth_secure_write_failed", "reason": str(exc)}

    result: dict[str, Any] = {
        "ok": True,
        "access_token_expiring": expires_in > 0,
        "refresh_token_present": bool(rotated_refresh_token),
        "refresh_token_source": "local" if refresh_source == "local" else "codespaces_secret",
        "synced_codespaces": False,
    }

    if sync_codespaces:
        try:
            from scripts.ci._token_resolver import resolve_credential
            from scripts.ci.codespace_auth_bootstrap import set_codespace_secret

            repository = os.environ.get("GITHUB_REPOSITORY", "Aries-Serpent/_codex_")
            owner, repo = repository.split("/", 1)
            resolution = resolve_credential("repo_variable_write", repository=repository)
            status_repo, repo_payload = api_json(
                "GET",
                API_ROOT + f"/repos/{owner}/{repo}",
                resolution.token,
            )
            repo_id = int(repo_payload.get("id", 0) or 0)
            if status_repo == 200 and repo_id:
                access_synced, _ = set_codespace_secret(
                    resolution.token,
                    repo_id,
                    "GITHUB_APP_USER_ACCESS_TOKEN",
                    access_token,
                )
                refresh_synced, _ = set_codespace_secret(
                    resolution.token,
                    repo_id,
                    "GITHUB_APP_USER_REFRESH_TOKEN",
                    rotated_refresh_token,
                )
                result["synced_codespaces"] = access_synced and refresh_synced
        except (ImportError, OSError, RuntimeError, TokenResolutionError, KeyError, ValueError):
            result["synced_codespaces"] = False

    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--device-start", action="store_true")
    parser.add_argument("--device-poll", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--sync-codespaces", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.device_start:
        report = device_start()
    elif args.device_poll:
        report = device_poll(sync_codespaces=args.sync_codespaces)
    elif args.refresh:
        report = refresh_user_token(sync_codespaces=args.sync_codespaces)
    else:
        report = status_report()

    if args.json:
        # Never serialize the complete OAuth payload.  This CLI output is
        # allowlisted by key so access/refresh credentials cannot reach logs.
        output = {
            "ok": bool(report.get("ok")),
            "error": str(report.get("error", "")),
            "access_token_present": bool(report.get("access_token_present")),
            "refresh_token_present": bool(report.get("refresh_token_present")),
            "access_token_valid": bool(report.get("access_token_valid")),
            "synced_codespaces": bool(report.get("synced_codespaces")),
        }
        if args.device_start:
            output.update(
                {
                    "verification_uri": str(report.get("verification_uri", "")),
                    "user_code": str(report.get("user_code", "")),
                    "expires_in": int(report.get("expires_in", 0) or 0),
                }
            )
        print(json.dumps(output, sort_keys=True))
    else:
        print(json.dumps({"ok": bool(report.get("ok"))}, sort_keys=True))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
