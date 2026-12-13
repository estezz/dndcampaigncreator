"""Unit tests for HTTPS/TLS support, reverse-proxy headers, and security middleware."""

import subprocess
from pathlib import Path

import pytest


class TestHttpsConfiguration:
    """Verify TLS env helpers, ProxyFix, HSTS/security headers, and HTTPS redirect."""

    def test_is_https_enabled_and_resolve_ssl_context(self, monkeypatch, tmp_path):
        from main import is_https_enabled, resolve_ssl_context

        monkeypatch.delenv("ENABLE_HTTPS", raising=False)
        monkeypatch.delenv("TLS_CERT_FILE", raising=False)
        monkeypatch.delenv("TLS_KEY_FILE", raising=False)
        assert is_https_enabled() is False
        assert resolve_ssl_context() is None

        cert = tmp_path / "cert.pem"
        key = tmp_path / "key.pem"
        cert.write_text("CERT", encoding="utf-8")
        key.write_text("KEY", encoding="utf-8")

        monkeypatch.setenv("ENABLE_HTTPS", "1")
        monkeypatch.setenv("TLS_CERT_FILE", str(cert))
        monkeypatch.setenv("TLS_KEY_FILE", str(key))
        assert is_https_enabled() is True
        assert resolve_ssl_context() == (str(cert), str(key))

        # Explicit disable overrides configured paths
        monkeypatch.setenv("ENABLE_HTTPS", "0")
        assert is_https_enabled() is False
        assert resolve_ssl_context() is None

    def test_resolve_ssl_context_raises_when_files_missing(self, monkeypatch, tmp_path):
        from main import resolve_ssl_context

        monkeypatch.setenv("ENABLE_HTTPS", "1")
        monkeypatch.setenv("TLS_CERT_FILE", str(tmp_path / "missing_cert.pem"))
        monkeypatch.setenv("TLS_KEY_FILE", str(tmp_path / "missing_key.pem"))

        with pytest.raises(FileNotFoundError, match="generate_ssl_cert.sh"):
            resolve_ssl_context()

    def test_security_headers_and_hsts_on_https_and_proxied_https(self):
        from main import app

        app.testing = True
        with app.test_client() as client:
            # Plain HTTP gets baseline security headers but not HSTS
            http_resp = client.get("/")
            assert http_resp.status_code == 200
            assert http_resp.headers["X-Content-Type-Options"] == "nosniff"
            assert http_resp.headers["X-Frame-Options"] == "SAMEORIGIN"
            assert http_resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
            assert "Strict-Transport-Security" not in http_resp.headers

            # Direct HTTPS request receives HSTS
            https_resp = client.get("/", base_url="https://localhost:8000")
            assert https_resp.status_code == 200
            assert "max-age=31536000" in https_resp.headers["Strict-Transport-Security"]

            # Reverse-proxied HTTPS (Nginx X-Forwarded-Proto: https) receives HSTS via ProxyFix
            proxied_resp = client.get("/", headers={"X-Forwarded-Proto": "https"})
            assert proxied_resp.status_code == 200
            assert "max-age=31536000" in proxied_resp.headers["Strict-Transport-Security"]

    def test_force_https_redirects_http_and_allows_https(self):
        from main import app

        prev_force = app.config.get("FORCE_HTTPS", False)
        app.config["FORCE_HTTPS"] = True
        app.testing = True
        try:
            with app.test_client() as client:
                http_resp = client.get("/", base_url="http://example.com")
                assert http_resp.status_code == 301
                assert http_resp.headers["Location"] == "https://example.com/"

                https_resp = client.get("/", base_url="https://example.com")
                assert https_resp.status_code == 200

                proxied_resp = client.get(
                    "/", base_url="http://example.com", headers={"X-Forwarded-Proto": "https"}
                )
                assert proxied_resp.status_code == 200
        finally:
            app.config["FORCE_HTTPS"] = prev_force

    def test_create_app_enables_secure_cookies_when_https_enabled(self, monkeypatch):
        from main import create_app

        monkeypatch.setenv("ENABLE_HTTPS", "1")
        https_app = create_app()
        assert https_app.config["SESSION_COOKIE_HTTPONLY"] is True
        assert https_app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
        assert https_app.config["SESSION_COOKIE_SECURE"] is True
        assert https_app.config["PREFERRED_URL_SCHEME"] == "https"

    def test_generate_ssl_cert_script_creates_pem_files(self, tmp_path):
        script = (Path(__file__).parent / ".." / ".." / "generate_ssl_cert.sh").resolve()
        cert_file = tmp_path / "cert.pem"
        key_file = tmp_path / "key.pem"

        env = {
            "PATH": "/usr/bin:/bin",
            "TLS_CERT_FILE": str(cert_file),
            "TLS_KEY_FILE": str(key_file),
        }
        proc = subprocess.run([str(script)], env=env, capture_output=True, text=True, check=True)
        assert cert_file.is_file()
        assert key_file.is_file()
        assert "BEGIN CERTIFICATE" in cert_file.read_text(encoding="utf-8")
        assert "Generated self-signed TLS certificate" in proc.stdout
        assert (key_file.stat().st_mode & 0o777) == 0o600
