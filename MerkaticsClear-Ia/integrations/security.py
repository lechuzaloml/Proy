import ipaddress
import socket
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError


_BLOCKED_METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata.azure.internal",
    "instance-data.ec2.internal",
}


def _fernet():
    key = getattr(settings, "INTEGRATIONS_ENCRYPTION_KEY", "").strip()
    if not key:
        raise ImproperlyConfigured(
            "Configura INTEGRATIONS_ENCRYPTION_KEY para usar las integraciones."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (UnicodeEncodeError, ValueError, TypeError) as error:
        raise ImproperlyConfigured(
            "INTEGRATIONS_ENCRYPTION_KEY no es una clave Fernet válida."
        ) from error


def cifrar_secreto(secret):
    return _fernet().encrypt(secret.encode("utf-8")).decode("ascii")


def descifrar_secreto(encrypted_secret):
    try:
        return _fernet().decrypt(encrypted_secret.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError, ValueError) as error:
        raise ImproperlyConfigured(
            "No se pudo descifrar el secreto de la integración."
        ) from error


def resolver_url_destino(value):
    try:
        parsed = urlsplit(value)
        hostname = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError as error:
        raise ValidationError("La URL de destino no es válida.") from error

    if (
        not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or hostname in _BLOCKED_METADATA_HOSTS
        or port == 0
    ):
        raise ValidationError("La URL de destino no es segura.")

    is_debug_localhost = (
        settings.DEBUG
        and parsed.scheme == "http"
        and hostname == "localhost"
    )
    if parsed.scheme != "https" and not is_debug_localhost:
        raise ValidationError("La URL de destino debe usar HTTPS.")

    try:
        addresses = {
            ipaddress.ip_address(result[4][0].split("%", 1)[0])
            for result in socket.getaddrinfo(
                hostname,
                port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        }
    except (OSError, ValueError) as error:
        raise ValidationError("No se pudo resolver el host de destino.") from error

    if not addresses:
        raise ValidationError("El host de destino no tiene direcciones válidas.")
    ips = tuple(
        str(address)
        for address in sorted(addresses, key=lambda address: (address.version, address.packed))
    )
    validar_ips_destino(value, ips)
    return ips


def validar_ips_destino(url, ips):
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
        addresses = tuple(ipaddress.ip_address(ip) for ip in ips)
    except (TypeError, ValueError) as error:
        raise ValidationError("Las direcciones del destino no son válidas.") from error
    if (
        not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or hostname in _BLOCKED_METADATA_HOSTS
        or port == 0
    ):
        raise ValidationError("La URL de destino no es segura.")
    is_debug_localhost = (
        settings.DEBUG
        and parsed.scheme == "http"
        and hostname == "localhost"
    )
    if parsed.scheme != "https" and not is_debug_localhost:
        raise ValidationError("La URL de destino debe usar HTTPS.")
    if not addresses:
        raise ValidationError("El host de destino no tiene direcciones válidas.")
    if is_debug_localhost:
        if any(not address.is_loopback for address in addresses):
            raise ValidationError("localhost debe resolver únicamente a loopback.")
    elif any(not address.is_global for address in addresses):
        raise ValidationError("El destino no puede resolver a una IP no pública.")
    return tuple(str(address) for address in addresses)


def validar_url_destino(value):
    resolver_url_destino(value)
    return value
