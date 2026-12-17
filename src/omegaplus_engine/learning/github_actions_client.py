"""Authenticated GitHub Actions REST retrieval for MODEL-38 evidence inputs.

The API bearer token is sent only to api.github.com. Artifact downloads follow
one HTTPS redirect to an explicitly allow-listed GitHub artifact storage host;
the bearer token is never forwarded to that signed download URL.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


_API = "https://api.github.com"
_API_VERSION = "2022-11-28"
_MAX_JSON_BYTES = 16 * 1024 * 1024
_MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
_ALLOWED_REDIRECT_SUFFIXES = (
    "githubusercontent.com",
    "blob.core.windows.net",
    "actions.githubusercontent.com",
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _valid_repo(repo: str) -> str:
    if not isinstance(repo, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("repo_full_name must be an owner/name pair")
    owner, name = repo.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValueError("repo owner and name cannot be dot path segments")
    return repo


def _validated_redirect(location: str) -> str:
    parsed = urllib.parse.urlsplit(location)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise ValueError("artifact redirect must use HTTPS without embedded credentials")
    if parsed.port not in (None, 443):
        raise ValueError("artifact redirect uses an unexpected port")
    if not any(host == suffix or host.endswith("." + suffix) for suffix in _ALLOWED_REDIRECT_SUFFIXES):
        raise ValueError("artifact redirect host is not an approved GitHub storage host")
    return location


class GitHubActionsClient:
    """Fetch one workflow run, its jobs/artifacts, and a selected ZIP archive."""

    def __init__(self, token: str, *, timeout: float = 20.0):
        if not isinstance(token, str) or not token.strip():
            raise ValueError("GitHub token is required")
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError("timeout must be positive")
        self._token = token.strip()
        self._timeout = float(timeout)
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _api_json(self, path: str) -> dict[str, Any]:
        if not path.startswith("/") or path.startswith("//") or ".." in path.split("/"):
            raise ValueError("GitHub API path must be a safe absolute API path")
        request = urllib.request.Request(
            _API + path,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer " + self._token,
                "X-GitHub-Api-Version": _API_VERSION,
                "User-Agent": "omegaplus-model-39",
            },
            method="GET",
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                if response.getcode() != 200:
                    raise ValueError("GitHub API returned a non-200 response")
                raw = response.read(_MAX_JSON_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise ValueError(f"GitHub API request failed with HTTP {exc.code}") from exc
        if len(raw) > _MAX_JSON_BYTES:
            raise ValueError("GitHub API JSON response exceeds 16 MiB")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("GitHub API returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("GitHub API response must be a JSON object")
        return payload

    def _download_archive(self, repo: str, artifact_id: int) -> bytes:
        path = f"/repos/{repo}/actions/artifacts/{artifact_id}/zip"
        request = urllib.request.Request(
            _API + path,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer " + self._token,
                "X-GitHub-Api-Version": _API_VERSION,
                "User-Agent": "omegaplus-model-39",
            },
            method="GET",
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                raise ValueError("artifact endpoint did not return the required redirect")
        except urllib.error.HTTPError as exc:
            if exc.code not in (302, 303, 307, 308):
                raise ValueError(f"GitHub artifact download failed with HTTP {exc.code}") from exc
            location = exc.headers.get("Location")
            if not location:
                raise ValueError("GitHub artifact redirect omitted Location") from exc
        signed_url = _validated_redirect(location)
        # Deliberately omit Authorization and all GitHub API headers here.
        signed_request = urllib.request.Request(
            signed_url,
            headers={"User-Agent": "omegaplus-model-39"},
            method="GET",
        )
        try:
            with self._opener.open(signed_request, timeout=self._timeout) as response:
                if response.getcode() != 200:
                    raise ValueError("artifact storage returned a non-200 response")
                content_length = response.headers.get("Content-Length")
                if content_length is not None:
                    try:
                        if int(content_length) > _MAX_ARCHIVE_BYTES:
                            raise ValueError("artifact ZIP exceeds 256 MiB")
                    except ValueError as exc:
                        if str(exc) == "artifact ZIP exceeds 256 MiB":
                            raise
                        raise ValueError("artifact Content-Length is invalid") from exc
                data = response.read(_MAX_ARCHIVE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise ValueError(f"artifact storage download failed with HTTP {exc.code}") from exc
        if not data or len(data) > _MAX_ARCHIVE_BYTES:
            raise ValueError("artifact ZIP is empty or exceeds 256 MiB")
        return data

    def fetch_evidence_inputs(
        self,
        repo_full_name: str,
        run_id: int,
        *,
        artifact_name: str,
    ) -> dict[str, Any]:
        """Return raw GitHub snapshots plus verified-origin downloaded ZIP bytes."""
        repo = _valid_repo(repo_full_name)
        if not isinstance(run_id, int) or isinstance(run_id, bool) or run_id <= 0:
            raise ValueError("run_id must be a positive integer")
        if not isinstance(artifact_name, str) or not artifact_name.strip():
            raise ValueError("artifact_name must be non-empty")
        prefix = f"/repos/{repo}/actions/runs/{run_id}"
        run = self._api_json(prefix)
        jobs = self._api_json(prefix + "/jobs")
        artifacts = self._api_json(prefix + "/artifacts")
        items = artifacts.get("artifacts")
        if not isinstance(items, list):
            raise ValueError("GitHub artifacts response must contain an array")
        matches = [item for item in items if isinstance(item, dict) and item.get("name") == artifact_name]
        if len(matches) != 1:
            raise ValueError("exactly one matching workflow artifact is required")
        artifact = matches[0]
        artifact_id = artifact.get("id")
        if not isinstance(artifact_id, int) or isinstance(artifact_id, bool) or artifact_id <= 0:
            raise ValueError("GitHub artifact id is invalid")
        if artifact.get("expired") is not False:
            raise ValueError("GitHub artifact is expired or expiry status is missing")
        archive_bytes = self._download_archive(repo, artifact_id)
        return {
            "run": run,
            "jobs_response": jobs,
            "artifacts_response": artifacts,
            "artifact_archive_bytes": archive_bytes,
            "artifact_id": artifact_id,
            "api_origin_authenticated": True,
            "artifact_download_host_validated": True,
        }
