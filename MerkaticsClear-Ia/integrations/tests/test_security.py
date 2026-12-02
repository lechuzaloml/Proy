import hashlib
import hmac
import socket
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase, override_settings

from integrations.delivery import generar_firma
from integrations.security import (
    cifrar_secreto,
    descifrar_secreto,
    validar_ips_destino,
    validar_url_destino,
)


class WebhookSecurityTests(SimpleTestCase):
    def test_signature_matches_fixed_hmac_vector(self):
        body = b'{"ping":"ok"}'
        timestamp = "1700000000"
        expected = "v1=" + hmac.new(
            b"webhook-secret",
            b"1700000000." + body,
            hashlib.sha256,
        ).hexdigest()

        self.assertEqual(
            generar_firma("webhook-secret", timestamp, body),
            expected,
        )

    @override_settings(INTEGRATIONS_ENCRYPTION_KEY="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    def test_secret_is_encrypted_and_can_be_decrypted(self):
        secret = "plain-secret-not-stored"

        encrypted = cifrar_secreto(secret)

        self.assertNotIn(secret, encrypted)
        self.assertEqual(descifrar_secreto(encrypted), secret)

    @override_settings(INTEGRATIONS_ENCRYPTION_KEY="invalid")
    def test_invalid_fernet_key_fails_explicitly(self):
        with self.assertRaises(ImproperlyConfigured):
            cifrar_secreto("secret")

    @override_settings(DEBUG=False)
    @patch("integrations.security.socket.getaddrinfo")
    def test_https_public_destination_is_accepted(self, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ]

        self.assertEqual(
            validar_url_destino("https://hooks.example.test/path"),
            "https://hooks.example.test/path",
        )
        getaddrinfo.assert_called_once()

    @override_settings(DEBUG=False)
    @patch("integrations.security.socket.getaddrinfo")
    def test_destination_resolving_to_private_ip_is_rejected(self, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))
        ]

        with self.assertRaises(ValidationError):
            validar_url_destino("https://private.example.test/hook")

    @override_settings(DEBUG=False)
    def test_stored_non_public_ip_is_rejected_before_delivery(self):
        with self.assertRaises(ValidationError):
            validar_ips_destino(
                "https://hooks.example.test/",
                ["169.254.169.254"],
            )

    @override_settings(DEBUG=False)
    def test_non_https_and_cloud_metadata_hosts_are_rejected(self):
        with self.assertRaises(ValidationError):
            validar_url_destino("http://hooks.example.test/")
        with self.assertRaises(ValidationError):
            validar_url_destino("https://metadata.google.internal/")

    @override_settings(DEBUG=True)
    @patch("integrations.security.socket.getaddrinfo")
    def test_only_localhost_http_is_allowed_in_debug(self, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8000))
        ]

        self.assertEqual(
            validar_url_destino("http://localhost:8000/hook"),
            "http://localhost:8000/hook",
        )
        with self.assertRaises(ValidationError):
            validar_url_destino("http://127.0.0.1:8000/hook")
