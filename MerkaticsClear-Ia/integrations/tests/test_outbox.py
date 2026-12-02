import uuid
from unittest.mock import patch

from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from requests import Timeout

from contacts.models import Contacto, Diagnostico
from funnels.models import Cuestionario, Plantilla, VersionCuestionario
from funnels.tests.support import questionnaire_config, valid_contact_post
from integrations.models import EventoSaliente
from integrations.services import registrar_eventos_contacto
from integrations.tests.support import (
    create_contact_and_diagnosis,
    create_integration,
    create_workspace,
)
from workspaces.models import Workspace


class OutboxPayloadTests(TestCase):
    def setUp(self):
        self.workspace = create_workspace()
        self.integration = create_integration(self.workspace)

    def test_payload_contains_scoring_action_but_never_answers_or_results(self):
        contact, diagnosis = create_contact_and_diagnosis(self.workspace)

        with patch("integrations.services.entregar_evento"):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    events = registrar_eventos_contacto(
                        workspace=self.workspace,
                        contact=contact,
                        diagnosis=diagnosis,
                        event_types=("diagnostico.completado",),
                        created_at=timezone.now(),
                    )

        payload = events[0].payload
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertEqual(payload["tipo"], "diagnostico.completado")
        self.assertEqual(payload["contacto"]["consentimiento"]["aceptado"], True)
        self.assertEqual(payload["diagnostico"]["segmento"], "segmento-privado")
        self.assertEqual(payload["diagnostico"]["porcentaje"], 75)
        self.assertEqual(
            payload["accion_sugerida"],
            {"accion": "iniciar_seguimiento", "etiqueta": "Prioridad alta"},
        )
        self.assertNotIn("respuestas", payload["diagnostico"])
        self.assertNotIn("resultado", payload["diagnostico"])

    def test_non_scoring_questionnaire_omits_score_and_segment(self):
        contact, diagnosis = create_contact_and_diagnosis(
            self.workspace,
            uses_scoring=False,
        )

        with patch("integrations.services.entregar_evento"):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    event = registrar_eventos_contacto(
                        workspace=self.workspace,
                        contact=contact,
                        diagnosis=diagnosis,
                        event_types=("diagnostico.completado",),
                    )[0]

        self.assertNotIn("segmento", event.payload["diagnostico"])
        self.assertNotIn("porcentaje", event.payload["diagnostico"])
        self.assertIsNone(event.payload["accion_sugerida"])

    def test_events_are_not_created_without_consent(self):
        contact, diagnosis = create_contact_and_diagnosis(self.workspace)
        contact.consentimiento_version = ""
        contact.save(update_fields=["consentimiento_version", "actualizado"])

        with transaction.atomic():
            events = registrar_eventos_contacto(
                workspace=self.workspace,
                contact=contact,
                diagnosis=diagnosis,
                event_types=("contacto.creado", "diagnostico.completado"),
            )

        self.assertEqual(events, [])
        self.assertEqual(EventoSaliente.objects.para(self.workspace).count(), 0)


class PublicOutboxIntegrationTests(TestCase):
    def setUp(self):
        self.workspace = Workspace.objects.create(
            slug="public-outbox",
            nombre="Empresa pública",
        )
        configuration = questionnaire_config()
        self.questionnaire = Cuestionario.objects.para(self.workspace).create(
            nombre="Diagnóstico público",
            estado=Cuestionario.Estado.PUBLICADO,
            configuracion=configuration,
            version_actual=1,
        )
        VersionCuestionario.objects.para(self.workspace).create(
            cuestionario=self.questionnaire,
            numero=1,
            configuracion=configuration,
            publicada=True,
        )
        self.integration = create_integration(self.workspace)

    def test_real_submission_creates_outbox_rows_atomically(self):
        attempt = uuid.uuid4()
        with patch("integrations.services.entregar_evento") as deliver:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    f"/c/{self.workspace.slug}/{self.questionnaire.uid}/",
                    valid_contact_post(attempt),
                )

        self.assertEqual(response.status_code, 200)
        contact = Contacto.objects.para(self.workspace).get(attempt_id=attempt)
        diagnosis = Diagnostico.objects.para(self.workspace).get(contacto=contact)
        events = list(EventoSaliente.objects.para(self.workspace).order_by("tipo"))
        self.assertEqual(
            [event.tipo for event in events],
            ["contacto.creado", "diagnostico.completado"],
        )
        self.assertEqual(events[0].payload["contacto"]["uid"], str(contact.uid))
        self.assertEqual(
            events[1].payload["diagnostico"]["uid"],
            str(diagnosis.uid),
        )
        self.assertEqual(deliver.call_count, 2)

    def test_demo_submission_does_not_create_contact_or_outbox_events(self):
        configuration = questionnaire_config()
        Plantilla.objects.create(
            slug="outbox-demo",
            nombre="Demostración",
            configuracion=configuration,
        )

        response = self.client.post(
            "/biblioteca/outbox-demo/probar/",
            valid_contact_post(uuid.uuid4(), consentimiento=""),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Contacto.objects.para(self.workspace).count(), 0)
        self.assertEqual(EventoSaliente.objects.para(self.workspace).count(), 0)

    def test_failed_network_delivery_does_not_undo_contact_or_event(self):
        attempt = uuid.uuid4()
        with patch(
            "integrations.delivery.requests.Session.post",
            side_effect=Timeout(),
        ), patch(
            "integrations.delivery.validar_ips_destino",
            return_value=("8.8.8.8",),
        ):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    f"/c/{self.workspace.slug}/{self.questionnaire.uid}/",
                    valid_contact_post(attempt),
                )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Contacto.objects.para(self.workspace).filter(attempt_id=attempt).exists())
        self.assertEqual(EventoSaliente.objects.para(self.workspace).count(), 2)
        self.assertTrue(
            all(
                event.estado == EventoSaliente.Estado.PENDIENTE
                and event.intentos == 1
                for event in EventoSaliente.objects.para(self.workspace)
            )
        )
