import logging
import secrets
import uuid

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from integrations.constants import EVENT_TYPES, MAX_BATCH_SIZE
from integrations.delivery import entregar_evento, procesar_eventos_pendientes
from integrations.models import EventoSaliente, IntegracionSaliente
from integrations.payloads import crear_payload
from integrations.security import cifrar_secreto
from workspaces.models import Workspace


logger = logging.getLogger(__name__)
MAX_INTEGRATIONS_PER_WORKSPACE = 3


def crear_secreto():
    return secrets.token_urlsafe(32)


def _entregar_despues_de_commit(event_uid):
    try:
        entregar_evento(event_uid)
    except DatabaseError:
        logger.error(
            "No se pudo iniciar la entrega del evento saliente %s por un error de base de datos.",
            event_uid,
        )


def _programar_entrega(event):
    transaction.on_commit(
        lambda event_uid=event.uid: _entregar_despues_de_commit(event_uid)
    )


def crear_integracion(workspace, *, usuario, **fields):
    if not connection.in_atomic_block:
        raise RuntimeError("La creación requiere una transacción activa.")
    workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
    if IntegracionSaliente.objects.para(workspace).count() >= MAX_INTEGRATIONS_PER_WORKSPACE:
        raise ValidationError(
            f"Cada empresa puede tener hasta {MAX_INTEGRATIONS_PER_WORKSPACE} integraciones."
        )

    secret = crear_secreto()
    integration = IntegracionSaliente.objects.para(workspace).create(
        **fields,
        creada_por=usuario,
        secreto_cifrado=cifrar_secreto(secret),
    )
    return integration, secret


def regenerar_secreto(integration):
    secret = crear_secreto()
    integration.secreto_cifrado = cifrar_secreto(secret)
    integration.save(update_fields=["secreto_cifrado", "actualizado"])
    return secret


def _crear_evento(
    integration,
    event_type,
    *,
    contact=None,
    diagnosis=None,
    created_at=None,
):
    event_id = uuid.uuid4()
    payload = crear_payload(
        event_id=event_id,
        event_type=event_type,
        workspace=integration.workspace,
        integration=integration,
        contact=contact,
        diagnosis=diagnosis,
        created_at=created_at,
    )
    event = EventoSaliente.objects.para(integration.workspace).create(
        integracion=integration,
        tipo=event_type,
        id_evento=event_id,
        payload=payload,
    )
    _programar_entrega(event)
    return event


def registrar_eventos_contacto(
    *,
    workspace,
    contact,
    diagnosis,
    event_types,
    created_at=None,
):
    if not connection.in_atomic_block:
        raise RuntimeError("Los eventos deben crearse en la transacción del contacto.")
    if not contact.consentimiento_version or not contact.consentimiento_fecha:
        return []

    event_types = tuple(dict.fromkeys(event_types))
    selected_types = set(event_types)
    if not selected_types.issubset(EVENT_TYPES):
        raise ValueError("Se recibió un tipo de evento no reconocido.")
    integrations = (
        IntegracionSaliente.objects.para(workspace)
        .filter(activa=True)
        .order_by("creado", "pk")
    )
    return [
        _crear_evento(
            integration,
            event_type,
            contact=contact,
            diagnosis=diagnosis,
            created_at=created_at or timezone.now(),
        )
        for integration in integrations
        for event_type in event_types
        if event_type in integration.eventos_habilitados
    ]


def registrar_evento_ping(integration):
    if not connection.in_atomic_block:
        raise RuntimeError("El evento de prueba requiere una transacción activa.")
    if not integration.activa:
        raise ValidationError("Activa la integración antes de enviar una prueba.")
    return _crear_evento(
        integration,
        "prueba.ping",
        created_at=timezone.now(),
    )


def reintentar_evento(event):
    if not connection.in_atomic_block:
        raise RuntimeError("El reintento requiere una transacción activa.")
    if event.estado != EventoSaliente.Estado.FALLIDO:
        raise ValidationError("Solo se pueden reintentar eventos fallidos.")
    if not event.integracion.activa:
        raise ValidationError("Activa la integración antes de reintentar.")
    event.estado = EventoSaliente.Estado.PENDIENTE
    event.intentos = 0
    event.proximo_intento = None
    event.ultimo_codigo_http = None
    event.ultimo_error = ""
    event.enviado_en = None
    event.save(
        update_fields=[
            "estado",
            "intentos",
            "proximo_intento",
            "ultimo_codigo_http",
            "ultimo_error",
            "enviado_en",
            "actualizado",
        ]
    )
    _programar_entrega(event)
    return event


def procesar_lote(limit=MAX_BATCH_SIZE):
    return procesar_eventos_pendientes(limit)
