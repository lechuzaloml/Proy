from django.utils import timezone

from contacts.models import Contacto, Diagnostico
from funnels.models import Cuestionario
from integrations.models import IntegracionSaliente
from integrations.security import cifrar_secreto
from workspaces.models import Workspace


def create_workspace(slug="integration-company"):
    return Workspace.objects.create(slug=slug, nombre="Empresa de integración")


def create_integration(workspace, **overrides):
    values = {
        "nombre": "CRM de prueba",
        "url_destino": "https://hooks.example.test/events",
        "destino_ips": ["8.8.8.8"],
        "secreto_cifrado": cifrar_secreto("prueba-secreta"),
        "eventos_habilitados": [
            "contacto.creado",
            "diagnostico.completado",
            "contacto.estado_actualizado",
        ],
        "mapeo_segmentos": {
            "segmento-privado": {
                "accion": "iniciar_seguimiento",
                "etiqueta": "Prioridad alta",
            }
        },
    }
    values.update(overrides)
    return IntegracionSaliente.objects.para(workspace).create(**values)


def create_contact_and_diagnosis(workspace, *, uses_scoring=True):
    contact = Contacto.objects.para(workspace).create(
        nombre="Prospecto de prueba",
        correo="prospecto@example.test",
        telefono="5551234567",
        consentimiento_version="aviso-v1",
        consentimiento_fecha=timezone.now(),
        origen="cuestionario-publico",
    )
    questionnaire = Cuestionario.objects.para(workspace).create(
        nombre="Diagnóstico de prueba",
        configuracion={"usa_scoring": uses_scoring},
    )
    diagnosis = Diagnostico.objects.para(workspace).create(
        contacto=contact,
        cuestionario=questionnaire,
        version=1,
        respuestas={
            "pregunta-privada": {
                "tipo": "texto",
                "valor_legible": "No debe salir del sistema",
            }
        },
        puntaje_total=3,
        puntaje_maximo=4,
        porcentaje=75,
        segmento="segmento-privado",
        puntaje_por_dimension={"Ventas": 75},
        resultado={"contenido": "Resultado privado"},
    )
    return contact, diagnosis
