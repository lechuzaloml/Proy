import hashlib
import hmac
import json
from datetime import timedelta
from urllib.parse import urlsplit

import requests
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from integrations.constants import (
    CONNECT_TIMEOUT_SECONDS,
    MAX_ATTEMPTS,
    MAX_BATCH_SIZE,
    MAX_PAYLOAD_BYTES,
    MAX_RESPONSE_BYTES,
    READ_TIMEOUT_SECONDS,
    RETRY_DELAYS,
)
from integrations.models import EventoSaliente
from integrations.security import descifrar_secreto, validar_ips_destino
from integrations.transport import PinnedIPAdapter


def generar_firma(secret, timestamp, body):
    signed_content = timestamp.encode("ascii") + b"." + body
    digest = hmac.new(
        secret.encode("utf-8"),
        signed_content,
        hashlib.sha256,
    ).hexdigest()
    return f"v1={digest}"


def _leer_respuesta_limitada(response):
    received = 0
    for chunk in response.iter_content(chunk_size=4096):
        if not chunk:
            continue
        received += len(chunk)
        if received > MAX_RESPONSE_BYTES:
            return False
    return True


def _post_event(integration, event):
    resolved_addresses = validar_ips_destino(
        integration.url_destino,
        integration.destino_ips,
    )
    body = json.dumps(
        event.payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(body) > MAX_PAYLOAD_BYTES:
        return None, "El payload supera el tamaño permitido."

    secret = descifrar_secreto(integration.secreto_cifrado)
    timestamp = str(int(timezone.now().timestamp()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "ClearIA-Webhooks/1.0",
        "X-ClearIA-Event": event.tipo,
        "X-ClearIA-Delivery": str(event.id_evento),
        "X-ClearIA-Timestamp": timestamp,
        "X-ClearIA-Signature": generar_firma(secret, timestamp, body),
    }

    with requests.Session() as session:
        session.trust_env = False
        scheme = urlsplit(integration.url_destino).scheme
        session.mount(f"{scheme}://", PinnedIPAdapter(resolved_addresses[0]))
        with session.post(
            integration.url_destino,
            data=body,
            headers=headers,
            timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
            allow_redirects=False,
            stream=True,
        ) as response:
            if not _leer_respuesta_limitada(response):
                return response.status_code, "La respuesta supera el tamaño permitido."
            if 200 <= response.status_code < 300:
                return response.status_code, ""
            return response.status_code, "El destino respondió con un código no exitoso."


def _guardar_fallo(event, status_code, error, now):
    event.ultimo_codigo_http = status_code
    event.ultimo_error = error[:240]
    event.enviado_en = None
    if event.intentos >= MAX_ATTEMPTS:
        event.estado = EventoSaliente.Estado.FALLIDO
        event.proximo_intento = None
    else:
        delay_index = min(event.intentos - 1, len(RETRY_DELAYS) - 1)
        event.estado = EventoSaliente.Estado.PENDIENTE
        event.proximo_intento = now + RETRY_DELAYS[delay_index]


def entregar_evento(event_uid):
    now = timezone.now()
    with transaction.atomic():
        event = (
            EventoSaliente.objects.sin_alcance()
            .select_for_update()
            .select_related("integracion", "workspace")
            .filter(uid=event_uid)
            .first()
        )
        if (
            event is None
            or event.estado != EventoSaliente.Estado.PENDIENTE
            or not event.integracion.activa
        ):
            return False
        if (
            event.proximo_intento is not None
            and event.proximo_intento > now
        ):
            return False

        event.intentos += 1
        try:
            status_code, error = _post_event(event.integracion, event)
        except ValidationError:
            status_code, error = None, "El destino configurado no es seguro."
        except ImproperlyConfigured:
            status_code, error = None, "No se pudo usar el secreto de la integración."
        except (requests.RequestException, OSError, TypeError, ValueError):
            status_code, error = None, "No se pudo conectar con el destino."

        event.ultimo_codigo_http = status_code
        event.ultimo_error = error[:240]
        if not error and status_code is not None:
            event.estado = EventoSaliente.Estado.ENVIADO
            event.proximo_intento = None
            event.enviado_en = now
        else:
            _guardar_fallo(event, status_code, error, now)
        event.save(
            update_fields=[
                "intentos",
                "estado",
                "proximo_intento",
                "ultimo_codigo_http",
                "ultimo_error",
                "enviado_en",
                "actualizado",
            ]
        )
        return event.estado == EventoSaliente.Estado.ENVIADO


def procesar_eventos_pendientes(limit=MAX_BATCH_SIZE):
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise ValueError("El límite debe ser un entero.")
    if limit < 1 or limit > MAX_BATCH_SIZE:
        raise ValueError(f"El límite debe estar entre 1 y {MAX_BATCH_SIZE}.")

    now = timezone.now()
    due_events = list(
        EventoSaliente.objects.sin_alcance()
        .filter(estado=EventoSaliente.Estado.PENDIENTE)
        .filter(integracion__activa=True)
        .filter(Q(proximo_intento__isnull=True) | Q(proximo_intento__lte=now))
        .order_by("creado")
        .values_list("uid", flat=True)[:limit]
    )
    sent = sum(bool(entregar_evento(event_uid)) for event_uid in due_events)
    return {"procesados": len(due_events), "enviados": sent}
