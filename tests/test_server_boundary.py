"""Request boundary checks use only an isolated workspace."""

from http.client import HTTPConnection
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]
import common
import server


@pytest.fixture
def boundary(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()

    def request(method="GET", host=None, origin=None, headers=(), body=b"", authorized=False):
        if authorized:
            class TokenParser(HTMLParser):
                token = None

                def handle_starttag(self, tag, attrs):
                    attrs = dict(attrs)
                    if tag == "meta" and attrs.get("name") == "workspace-token":
                        self.token = attrs.get("content")

            page = HTTPConnection("127.0.0.1", http.server_port, timeout=5)
            page.request("GET", "/", headers={"Host": f"localhost:{http.server_port}"})
            response = page.getresponse()
            assert response.status == 200
            parser = TokenParser()
            parser.feed(response.read().decode("utf-8"))
            page.close()
            assert parser.token
            headers = (*headers, ("X-Workspace-Token", parser.token))
            origin = "http://localhost:{port}"
        connection = HTTPConnection("127.0.0.1", http.server_port, timeout=5)
        connection.putrequest(method, "/api/project/create" if method != "GET" else "/api/state", skip_host=True)
        if host is not None:
            connection.putheader("Host", host.format(port=http.server_port))
        if origin is not None:
            connection.putheader("Origin", origin.format(port=http.server_port))
        for key, value in headers:
            connection.putheader(key, value)
        connection.endheaders(body)
        response = connection.getresponse()
        status = response.status
        assert response.getheader("Content-Type").startswith("application/json")
        json.loads(response.read())
        connection.close()
        return status

    yield request, tmp_path, http.server_port
    http.shutdown()
    thread.join(timeout=3)
    http.server_close()


def snapshot(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_workspace_html_only_allows_same_origin_framing(boundary):
    _, _, port = boundary
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", "/")
    response = connection.getresponse()
    assert response.status == 200
    assert response.getheader("X-Frame-Options") == "SAMEORIGIN"
    assert response.getheader("Content-Security-Policy") == "frame-ancestors 'self'"
    response.read()
    connection.close()


@pytest.mark.parametrize("path", ["/api/export/invoice-pdf/example?project=p", "/api/export/invoice/example/pdf?project=p", "/api/export/marked-pdf/p/example?project=p"])
def test_pdf_render_requires_authenticated_post(boundary, path):
    _, workspace, port = boundary
    before = snapshot(workspace)
    for method, headers in (("GET", {}), ("POST", {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}),
                            ("POST", {"Content-Type": "application/json", "Origin": "https://evil.example"})):
        connection = HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request(method, path, body=b"{}" if method == "POST" else None, headers=headers)
        response = connection.getresponse()
        assert response.status == (405 if method == "GET" else 403)
        response.read()
        connection.close()
    assert snapshot(workspace) == before


@pytest.mark.parametrize("host", [None, "evil.example", "localhost:1", "127.0.0.1.evil.example:{port}", "[::1]:{port}"])
def test_rejects_unexpected_host(boundary, host):
    request, path, _ = boundary
    before = snapshot(path)
    assert request(host=host) == 403
    assert snapshot(path) == before


@pytest.mark.parametrize("method", ["GET", "POST", "PUT"])
@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://localhost:1", "http://localhost:{port}/"])
def test_rejects_unexpected_origin(boundary, method, origin):
    request, path, _ = boundary
    before = snapshot(path)
    assert request(method, "127.0.0.1:{port}", origin) == 403
    assert snapshot(path) == before


@pytest.mark.parametrize("host", ["localhost:{port}", "127.0.0.1:{port}"])
@pytest.mark.parametrize("origin", [None, "http://localhost:{port}", "http://127.0.0.1:{port}"])
def test_accepts_local_context(boundary, host, origin):
    request, _, _ = boundary
    assert request(host=host, origin=origin) == 200


@pytest.mark.parametrize("method", ["POST", "PUT"])
@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None])
def test_rejects_non_json_body(boundary, method, content_type):
    request, path, _ = boundary
    body = b'{"name":"Example"}'
    headers = [("Content-Length", str(len(body)))]
    if content_type:
        headers.append(("Content-Type", content_type))
    before = snapshot(path)
    assert request(method, "localhost:{port}", headers=headers, body=body, authorized=True) == 415
    assert snapshot(path) == before


def test_accepts_local_json_project_creation(boundary):
    request, path, _ = boundary
    body = b'{"name":"Example"}'
    headers = [("Content-Length", str(len(body))), ("Content-Type", "application/json; charset=utf-8")]
    assert request("POST", "localhost:{port}", headers=headers, body=body, authorized=True) == 200
    assert (path / "projects/example/project.json").exists()


def test_accepts_length_with_many_leading_zeroes(boundary):
    request, path, _ = boundary
    body = b'{"name":"Example"}'
    headers = [("Content-Length", "0" * 5000 + str(len(body))), ("Content-Type", "application/json")]
    assert request("POST", "localhost:{port}", headers=headers, body=body, authorized=True) == 200
    assert (path / "projects/example/project.json").exists()


@pytest.mark.parametrize("headers,status", [
    ([("Content-Length", "invalid")], 400),
    ([("Content-Length", "-1")], 400),
    ([("Content-Length", str(server.MAX_BODY + 1))], 413),
    ([("Content-Length", str(10 ** 20))], 413),
    ([("Content-Length", "0" * 5000 + str(server.MAX_BODY + 1))], 413),
    ([("Transfer-Encoding", "chunked")], 400),
    ([], 411),
])
def test_rejects_invalid_framing(boundary, headers, status):
    request, path, _ = boundary
    before = snapshot(path)
    assert request("POST", "localhost:{port}", headers=headers, authorized=True) == status
    assert snapshot(path) == before
