from __future__ import annotations

import io
import json
import urllib.error
import urllib.request

import pytest

from omegaplus_engine.learning.github_actions_client import (
    GitHubActionsClient,
    _valid_repo,
    _validated_redirect,
)


def test_repo_requires_owner_and_repository():
    assert _valid_repo("owner/repo") == "owner/repo"
    for value in ("", "owner", "../repo", "owner/repo/extra", "https://github.com/a/b"):
        with pytest.raises(ValueError):
            _valid_repo(value)


@pytest.mark.parametrize("url", [
    "http://evil.example/file",
    "https://evil.example/file",
    "https://githubusercontent.com.evil.example/file",
    "https://user@githubusercontent.com/file",
    "https://githubusercontent.com:444/file",
])
def test_redirect_rejects_untrusted_urls(url):
    with pytest.raises(ValueError):
        _validated_redirect(url)


def test_redirect_accepts_https_github_artifact_storage():
    url = "https://productionresultssa.blob.core.windows.net/container?sig=secret"
    assert _validated_redirect(url) == url


def test_constructor_requires_token_and_positive_timeout():
    with pytest.raises(ValueError):
        GitHubActionsClient("")
    with pytest.raises(ValueError):
        GitHubActionsClient("token", timeout=0)


class _Response:
    def __init__(self, body, status=200, headers=None):
        self._body = body
        self._status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def getcode(self):
        return self._status

    def read(self, limit=-1):
        return self._body[:limit]


class _Opener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _redirect(location):
    return urllib.error.HTTPError(
        "https://api.github.com/download",
        302,
        "Found",
        {"Location": location},
        io.BytesIO(),
    )


def test_api_json_sends_bearer_token_only_to_api_origin(monkeypatch):
    opener = _Opener([_Response(b'{"id":7}')])
    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: opener)
    client = GitHubActionsClient("secret-token")
    assert client._api_json("/repos/a/b/actions/runs/7") == {"id": 7}
    request = opener.requests[0]
    assert request.full_url.startswith("https://api.github.com/")
    assert request.get_header("Authorization") == "Bearer secret-token"


def test_archive_download_does_not_forward_bearer_token_to_signed_url(monkeypatch):
    archive = b"zip-bytes"
    storage_url = "https://assets.githubusercontent.com/download?sig=secret"
    opener = _Opener([
        _redirect(storage_url),
        _Response(archive, headers={"Content-Length": str(len(archive))}),
    ])
    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: opener)
    client = GitHubActionsClient("secret-token")
    assert client._download_archive("a/b", 9) == archive
    assert opener.requests[0].get_header("Authorization") == "Bearer secret-token"
    assert opener.requests[1].full_url == storage_url
    assert opener.requests[1].get_header("Authorization") is None


def test_archive_download_rejects_untrusted_redirect(monkeypatch):
    opener = _Opener([_redirect("https://attacker.example/steal")])
    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: opener)
    client = GitHubActionsClient("secret-token")
    with pytest.raises(ValueError, match="approved GitHub storage"):
        client._download_archive("a/b", 9)
    assert len(opener.requests) == 1


def test_archive_download_rejects_oversized_content_length(monkeypatch):
    opener = _Opener([
        _redirect("https://assets.githubusercontent.com/download?sig=secret"),
        _Response(b"x", headers={"Content-Length": str(300 * 1024 * 1024)}),
    ])
    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: opener)
    client = GitHubActionsClient("secret-token")
    with pytest.raises(ValueError, match="exceeds 256 MiB"):
        client._download_archive("a/b", 9)


def test_fetch_inputs_rejects_duplicate_artifact_names(monkeypatch):
    client = GitHubActionsClient("secret-token")
    responses = [
        {"id": 3},
        {"jobs": [{"id": 1}]},
        {"artifacts": [
            {"id": 10, "name": "model", "expired": False},
            {"id": 11, "name": "model", "expired": False},
        ]},
    ]
    monkeypatch.setattr(client, "_api_json", lambda path: responses.pop(0))
    monkeypatch.setattr(client, "_download_archive", lambda repo, artifact_id: b"zip")
    with pytest.raises(ValueError, match="exactly one"):
        client.fetch_evidence_inputs("owner/repo", 3, artifact_name="model")


def test_fetch_inputs_returns_all_provider_snapshots_and_archive(monkeypatch):
    client = GitHubActionsClient("secret-token")
    responses = [
        {"id": 3, "head_sha": "a" * 40},
        {"jobs": [{"id": 1}]},
        {"artifacts": [{"id": 10, "name": "model", "expired": False}]},
    ]
    monkeypatch.setattr(client, "_api_json", lambda path: responses.pop(0))
    monkeypatch.setattr(client, "_download_archive", lambda repo, artifact_id: b"verified-zip")
    result = client.fetch_evidence_inputs("owner/repo", 3, artifact_name="model")
    assert result["run"]["id"] == 3
    assert result["jobs_response"]["jobs"][0]["id"] == 1
    assert result["artifact_archive_bytes"] == b"verified-zip"
    assert result["artifact_id"] == 10
    assert result["api_origin_authenticated"] is True
    assert result["artifact_download_host_validated"] is True


def test_fetch_inputs_validates_run_id_and_artifact_name():
    client = GitHubActionsClient("secret-token")
    with pytest.raises(ValueError):
        client.fetch_evidence_inputs("owner/repo", True, artifact_name="model")
    with pytest.raises(ValueError):
        client.fetch_evidence_inputs("owner/repo", 1, artifact_name=" ")
