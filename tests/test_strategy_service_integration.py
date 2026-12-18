from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from omegaplus_engine.strategy.service_integration import (
    LoopbackHTTPHealthProbe,
    SystemdServiceSpec,
)


def test_systemd_unit_renders_hardened_non_root_service_without_shell():
    unit = SystemdServiceSpec(
        name="omegaplus-worker",
        description="OMEGAPLUS supervised worker",
        exec_start=["/usr/bin/python3", "-m", "omegaplus_engine.worker", "--label", "a b", "$HOME", "%n"],
        user="omegaplus",
        working_directory="/opt/omegaplus",
        environment_file="/etc/omegaplus/worker.env",
        memory_max="3G",
    ).render()
    assert 'User=omegaplus' in unit
    assert 'ExecStart="/usr/bin/python3" "-m" "omegaplus_engine.worker" "--label" "a b" "$$HOME" "%%n"' in unit
    assert "NoNewPrivileges=true" in unit
    assert "ProtectSystem=strict" in unit
    assert "KillMode=control-group" in unit
    assert "MemoryMax=3G" in unit
    assert "EnvironmentFile=/etc/omegaplus/worker.env" in unit


def test_systemd_spec_rejects_root_and_unsafe_paths():
    args = dict(
        name="omegaplus-worker", description="worker",
        exec_start=["/usr/bin/python3"], user="omegaplus",
        working_directory="/opt/omegaplus",
    )
    with pytest.raises(ValueError, match="non-root"):
        SystemdServiceSpec(**{**args, "user": "root"})
    with pytest.raises(ValueError, match="working_directory"):
        SystemdServiceSpec(**{**args, "working_directory": "/opt/omegaplus\nExecStart=/bin/sh"})
    with pytest.raises(ValueError, match="absolute"):
        SystemdServiceSpec(**{**args, "exec_start": ["python3"]})


def test_loopback_health_probe_checks_http_readiness():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        probe = LoopbackHTTPHealthProbe(
            f"http://127.0.0.1:{server.server_port}/health", timeout_seconds=1
        )
        assert probe(1234) is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("url", [
    "https://example.com/health",
    "http://192.168.1.2/health",
    "http://user:secret@127.0.0.1/health",
    "file:///etc/passwd",
])
def test_loopback_probe_rejects_non_loopback_or_credential_urls(url):
    with pytest.raises(ValueError):
        LoopbackHTTPHealthProbe(url)


def test_loopback_probe_does_not_follow_redirects():
    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/redirect-target")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        probe = LoopbackHTTPHealthProbe(
            f"http://127.0.0.1:{server.server_port}/health", timeout_seconds=1
        )
        assert probe() is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
