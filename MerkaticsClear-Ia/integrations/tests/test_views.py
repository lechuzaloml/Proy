import socket
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from contacts.models import Contacto
from integrations.models import EventoSaliente, IntegracionSaliente
from integrations.tests.support import (
    create_contact_and_diagnosis,
    create_integration,
    create_workspace,
)
from users.models import Usuario
from workspaces.models import Membresia


class IntegrationPanelTests(TestCase):
    def setUp(self):
        self.user = Usuario.objects.create(correo="owner@example.test")
        self.workspace = create_workspace("panel-company")
        self.membership = Membresia.objects.para(self.workspace).create(
            correo=self.user.correo,
            usuario=self.user,
            rol=Membresia.Rol.PROPIETARIO,
        )
        self.other_workspace = create_workspace("other-panel-company")
        self.other_integration = create_integration(self.other_workspace)
        session = self.client.session
        session["usuario_uid"] = str(self.user.uid)
        session.save()

    def test_workspace_scope_and_role_permissions_return_404(self):
        other_workspace_url = reverse(
            "integraciones",
            args=[self.other_workspace.uid],
        )
        self.assertEqual(self.client.get(other_workspace_url).status_code, 404)

        self.membership.rol = Membresia.Rol.USUARIO
        self.membership.save(update_fields=["rol"])
        own_workspace_url = reverse("integraciones", args=[self.workspace.uid])
        self.assertEqual(self.client.get(own_workspace_url).status_code, 404)
        self.membership.rol = Membresia.Rol.ADMIN
        self.membership.save(update_fields=["rol"])
        self.assertEqual(self.client.get(own_workspace_url).status_code, 200)

    def test_owner_navigation_keeps_contacts_and_library_links_visible(self):
        response = self.client.get(
            reverse("integraciones", args=[self.workspace.uid])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            reverse("contactos", args=[self.workspace.uid]),
        )
        self.assertContains(response, reverse("biblioteca"))

    @override_settings(DEBUG=True)
    @patch(
        "integrations.security.socket.getaddrinfo",
        return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8000))
        ],
    )
    def test_secret_is_shown_once_and_never_in_list(self, _getaddrinfo):
        response = self.client.post(
            reverse("integracion_crear", args=[self.workspace.uid]),
            {
                "nombre": "Receptor local",
                "url_destino": "http://localhost:8000/hook",
                "activa": "on",
                "eventos_habilitados": ["contacto.creado"],
                "mapeo_segmentos_json": "{}",
            },
        )

        self.assertEqual(response.status_code, 200)
        secret = response.context["secret_once"]
        integration = IntegracionSaliente.objects.para(self.workspace).get(
            nombre="Receptor local"
        )
        self.assertNotEqual(integration.secreto_cifrado, secret)
        self.assertContains(response, secret)

        list_response = self.client.get(
            reverse("integraciones", args=[self.workspace.uid])
        )
        self.assertEqual(list_response.status_code, 200)
        self.assertNotContains(list_response, secret)
        self.assertNotContains(list_response, "secreto_cifrado")

    def test_creating_more_than_three_integrations_is_rejected(self):
        for index in range(3):
            create_integration(
                self.workspace,
                nombre=f"Integración {index}",
                url_destino=f"https://hook-{index}.example.test/",
            )

        with override_settings(DEBUG=True), patch(
            "integrations.security.socket.getaddrinfo",
            return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8000))
            ],
        ):
            response = self.client.post(
                reverse("integracion_crear", args=[self.workspace.uid]),
                {
                    "nombre": "Integración extra",
                    "url_destino": "http://localhost:8000/hook",
                    "activa": "on",
                    "eventos_habilitados": ["contacto.creado"],
                    "mapeo_segmentos_json": "{}",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Cada empresa puede tener hasta 3 integraciones.")
        self.assertEqual(IntegracionSaliente.objects.para(self.workspace).count(), 3)

    def test_foreign_integration_uid_returns_404_for_edit_route(self):
        response = self.client.get(
            reverse(
                "integracion_editar",
                args=[self.workspace.uid, self.other_integration.uid],
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_foreign_integration_and_event_uids_return_404_for_retry_route(self):
        foreign_event = EventoSaliente.objects.para(
            self.other_workspace
        ).create(
            integracion=self.other_integration,
            tipo="contacto.creado",
            payload={"schema_version": "1.0"},
            estado=EventoSaliente.Estado.FALLIDO,
        )

        response = self.client.post(
            reverse(
                "integracion_reintentar_evento",
                args=[
                    self.workspace.uid,
                    self.other_integration.uid,
                    foreign_event.uid,
                ],
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_test_event_is_created_and_processed_after_commit(self):
        integration = create_integration(self.workspace)

        with patch("integrations.services.entregar_evento") as deliver:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    reverse(
                        "integracion_prueba",
                        args=[self.workspace.uid, integration.uid],
                    )
                )

        self.assertEqual(response.status_code, 302)
        event = EventoSaliente.objects.para(self.workspace).get()
        self.assertEqual(event.tipo, "prueba.ping")
        self.assertIsNone(event.payload["contacto"])
        self.assertIsNone(event.payload["diagnostico"])
        deliver.assert_called_once_with(event.uid)


class ContactStateOutboxTests(TestCase):
    def setUp(self):
        self.user = Usuario.objects.create(correo="lead-manager@example.test")
        self.workspace = create_workspace("contact-state-company")
        self.membership = Membresia.objects.para(self.workspace).create(
            correo=self.user.correo,
            usuario=self.user,
            rol=Membresia.Rol.USUARIO,
            ver_leads=True,
            gestionar_leads=True,
        )
        self.contact, self.diagnosis = create_contact_and_diagnosis(self.workspace)
        self.integration = create_integration(self.workspace)
        session = self.client.session
        session["usuario_uid"] = str(self.user.uid)
        session.save()

    def test_state_change_and_outbox_event_share_a_transaction(self):
        url = reverse(
            "contacto_detalle",
            args=[self.workspace.uid, self.contact.uid],
        )
        with patch("integrations.services.entregar_evento"):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    url,
                    {"accion": "estado", "estado": Contacto.Estado.CONTACTADO},
                )

        self.assertEqual(response.status_code, 302)
        self.contact.refresh_from_db()
        self.assertEqual(self.contact.estado, Contacto.Estado.CONTACTADO)
        event = EventoSaliente.objects.para(self.workspace).get()
        self.assertEqual(event.tipo, "contacto.estado_actualizado")
        self.assertEqual(
            event.payload["contacto"]["estado"],
            Contacto.Estado.CONTACTADO,
        )
        self.assertEqual(
            event.payload["diagnostico"]["uid"],
            str(self.diagnosis.uid),
        )

        with patch("integrations.services.entregar_evento"):
            response = self.client.post(
                url,
                {"accion": "estado", "estado": Contacto.Estado.CONTACTADO},
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(EventoSaliente.objects.para(self.workspace).count(), 1)


class OutgoingCronTests(TestCase):
    @override_settings(CRON_SECRET="cron-test-secret")
    def test_cron_requires_secret_and_accepts_bounded_get(self):
        url = reverse("procesar_eventos_salida_cron")

        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.post(
                url,
                HTTP_AUTHORIZATION="Bearer cron-test-secret",
            ).status_code,
            405,
        )
        response = self.client.get(
            url,
            HTTP_AUTHORIZATION="Bearer cron-test-secret",
            data={"limite": "101"},
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.get(
            url,
            HTTP_AUTHORIZATION="Bearer cron-test-secret",
            data={"limite": "5"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"procesados": 0, "enviados": 0})
