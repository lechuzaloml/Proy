import uuid

from django.utils import timezone


def crear_payload(
    *,
    event_id,
    event_type,
    workspace,
    integration,
    contact=None,
    diagnosis=None,
    created_at=None,
):
    payload = {
        "schema_version": "1.0",
        "id_evento": str(event_id),
        "tipo": event_type,
        "creado_en": (created_at or timezone.now()).isoformat(),
        "workspace": {
            "slug": workspace.slug,
            "nombre": workspace.nombre,
        },
        "contacto": None,
        "diagnostico": None,
        "accion_sugerida": None,
    }

    if contact is not None:
        payload["contacto"] = {
            "uid": str(contact.uid),
            "nombre": contact.nombre,
            "correo": contact.correo,
            "telefono": contact.telefono,
            "estado": contact.estado,
            "origen": contact.origen,
            "consentimiento": {
                "aceptado": bool(
                    contact.consentimiento_version
                    and contact.consentimiento_fecha
                ),
                "version": contact.consentimiento_version,
                "fecha": (
                    contact.consentimiento_fecha.isoformat()
                    if contact.consentimiento_fecha
                    else None
                ),
            },
        }

    if diagnosis is not None:
        questionnaire = diagnosis.cuestionario
        uses_scoring = (
            isinstance(questionnaire.configuracion, dict)
            and questionnaire.configuracion.get("usa_scoring") is True
        )
        diagnosis_payload = {
            "uid": str(diagnosis.uid),
            "cuestionario": {
                "uid": str(questionnaire.uid),
                "nombre": questionnaire.nombre,
            },
            "version": diagnosis.version,
            "completado_en": diagnosis.creado.isoformat(),
        }
        if uses_scoring:
            diagnosis_payload["segmento"] = diagnosis.segmento
            diagnosis_payload["porcentaje"] = diagnosis.porcentaje
            mapping = integration.mapeo_segmentos or {}
            action = mapping.get(diagnosis.segmento)
            if isinstance(action, dict):
                payload["accion_sugerida"] = {
                    "accion": action["accion"],
                    "etiqueta": action["etiqueta"],
                }
        payload["diagnostico"] = diagnosis_payload

    return payload


def nuevo_id_evento():
    return uuid.uuid4()
