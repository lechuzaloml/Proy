from datetime import timedelta
from io import StringIO

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from notifications.models import Notificacion
from notifications.services import limpiar_notificaciones
from users.models import Usuario
from workspaces.models import Membresia, Workspace


class NotificationViewsTests(TestCase):
    def setUp(self):
        self.owner = Usuario.objects.create(correo="notification-owner@example.com")
        self.other = Usuario.objects.create(correo="notification-other@example.com")
        self.workspace = Workspace.objects.create(
            slug="notification-company",
            nombre="Empresa de notificaciones",
        )
        Membresia.objects.para(self.workspace).create(
            correo=self.owner.correo,
            usuario=self.owner,
            rol=Membresia.Rol.PROPIETARIO,
        )

    def login(self, user):
        session = self.client.session
        session["usuario_uid"] = str(user.uid)
        session.save()

    def create_notification(self, usuario, *, key, **overrides):
        values = {
            "usuario": usuario,
            "workspace": self.workspace,
            "tipo": "prueba",
            "titulo": "Aviso de prueba",
            "mensaje": "Mensaje generado por servidor.",
            "url_interna": reverse("mi_evento", args=[self.workspace.uid]),
            "clave_evento": key,
        }
        values.update(overrides)
        return Notificacion.objects.create(**values)

    def test_opening_is_scoped_marks_read_and_escapes_text(self):
        notification = self.create_notification(
            self.owner,
            key="owner-event",
            titulo="<script>alert(1)</script>",
            mensaje="<b>Texto no confiable</b>",
        )
        self.login(self.other)
        foreign_url = reverse("abrir_notificacion", args=[notification.uid])
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        self.client.post(reverse("marcar_todas_leidas"))
        notification.refresh_from_db()
        self.assertFalse(notification.leida)

        self.login(self.owner)
        page = self.client.get(reverse("lista_notificaciones"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "&lt;script&gt;alert(1)&lt;/script&gt;", html=False)
        self.assertContains(page, "&lt;b&gt;Texto no confiable&lt;/b&gt;", html=False)
        self.assertNotContains(page, "<script>alert(1)</script>", html=False)
        opened = self.client.get(foreign_url)
        self.assertRedirects(
            opened,
            reverse("mi_evento", args=[self.workspace.uid]),
            fetch_redirect_response=False,
        )
        notification.refresh_from_db()
        self.assertTrue(notification.leida)

    def test_unread_counter_caps_at_nine_and_list_is_paginated(self):
        for index in range(21):
            self.create_notification(
                self.owner,
                key=f"page-{index}",
                titulo=f"Notificación {index}",
            )
        self.login(self.owner)
        response = self.client.get(reverse("lista_notificaciones"))
        self.assertContains(response, "9+")
        self.assertContains(response, 'aria-label="Notificaciones, 21 sin leer"')
        self.assertContains(response, "Página 1 de 2")
        second_page = self.client.get(
            reverse("lista_notificaciones"),
            {"page": 2, "estado": "no_leidas"},
        )
        self.assertContains(second_page, "Página 2 de 2")
        self.assertContains(second_page, "Notificación 0")
        self.assertContains(second_page, "?estado=no_leidas&amp;page=1")

    def test_status_filters_are_allowlisted_and_counts_are_user_scoped(self):
        self.create_notification(
            self.owner,
            key="owner-unread-one",
            titulo="Aviso no leído uno",
        )
        self.create_notification(
            self.owner,
            key="owner-unread-two",
            titulo="Aviso no leído dos",
        )
        self.create_notification(
            self.owner,
            key="owner-read",
            titulo="Aviso leído",
            leida=True,
        )
        self.create_notification(
            self.other,
            key="other-unread",
            titulo="Aviso ajeno",
        )
        self.login(self.owner)

        unread = self.client.get(
            reverse("lista_notificaciones"),
            {"estado": "no_leidas"},
        )
        self.assertContains(unread, "Aviso no leído uno")
        self.assertContains(unread, "Aviso no leído dos")
        self.assertNotContains(unread, "Aviso leído")
        self.assertNotContains(unread, "Aviso ajeno")
        self.assertContains(unread, "No leídas (2)")
        self.assertContains(unread, "Leídas (1)")
        self.assertContains(unread, "Todas (3)")
        self.assertContains(unread, 'href="?estado=no_leidas" aria-current="page"')
        self.assertContains(unread, 'name="csrfmiddlewaretoken"')

        read = self.client.get(
            reverse("lista_notificaciones"),
            {"estado": "leidas"},
        )
        self.assertContains(read, "Aviso leído")
        self.assertNotContains(read, "Aviso no leído uno")
        self.assertContains(read, 'href="?estado=leidas" aria-current="page"')

        all_notifications = self.client.get(
            reverse("lista_notificaciones"),
            {"estado": "todas"},
        )
        self.assertContains(all_notifications, "Aviso no leído uno")
        self.assertContains(all_notifications, "Aviso leído")
        self.assertNotContains(all_notifications, "Aviso ajeno")
        self.assertContains(all_notifications, 'href="?estado=todas" aria-current="page"')

        invalid = self.client.get(
            reverse("lista_notificaciones"),
            {"estado": "cualquier-valor"},
        )
        self.assertContains(invalid, "Aviso no leído uno")
        self.assertNotContains(invalid, "Aviso leído")
        self.assertContains(invalid, 'href="?estado=no_leidas" aria-current="page"')

    def test_mark_all_read_is_scoped_and_preserves_filter_with_confirmation(self):
        unread = self.create_notification(self.owner, key="bulk-unread")
        already_read = self.create_notification(
            self.owner,
            key="bulk-read",
            leida=True,
        )
        other_unread = self.create_notification(self.other, key="other-bulk-unread")
        self.login(self.owner)

        response = self.client.post(
            reverse("marcar_todas_leidas"),
            {"estado": "leidas"},
            follow=True,
        )

        self.assertRedirects(
            response,
            f"{reverse('lista_notificaciones')}?estado=leidas",
        )
        self.assertContains(response, "Notificaciones marcadas como leídas.")
        unread.refresh_from_db()
        already_read.refresh_from_db()
        other_unread.refresh_from_db()
        self.assertTrue(unread.leida)
        self.assertTrue(already_read.leida)
        self.assertFalse(other_unread.leida)

    def test_mark_as_unread_is_scoped_and_preserves_filter(self):
        notification = self.create_notification(
            self.owner,
            key="mark-unread",
            leida=True,
        )
        self.login(self.other)
        foreign_response = self.client.post(
            reverse("marcar_notificacion_no_leida", args=[notification.uid]),
            {"estado": "leidas"},
        )
        self.assertEqual(foreign_response.status_code, 404)
        notification.refresh_from_db()
        self.assertTrue(notification.leida)

        self.login(self.owner)
        response = self.client.post(
            reverse("marcar_notificacion_no_leida", args=[notification.uid]),
            {"estado": "leidas"},
            follow=True,
        )
        self.assertRedirects(
            response,
            f"{reverse('lista_notificaciones')}?estado=leidas",
        )
        self.assertContains(response, "La notificación se marcó como no leída.")
        notification.refresh_from_db()
        self.assertFalse(notification.leida)

    def test_private_header_counts_unread_notifications_with_one_query(self):
        self.login(self.owner)
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(
                reverse("mi_evento", args=[self.workspace.uid])
            )
        self.assertEqual(response.status_code, 200)
        notification_queries = [
            query
            for query in captured.captured_queries
            if "notifications_notificacion" in query["sql"]
        ]
        self.assertEqual(len(notification_queries), 1)

    def test_empty_notification_list_has_clear_message(self):
        self.login(self.owner)
        response = self.client.get(reverse("lista_notificaciones"))
        self.assertContains(response, "No tienes notificaciones sin leer.")
        self.assertNotContains(response, "Marcar todas como leídas")
        self.assertContains(
            self.client.get(
                reverse("lista_notificaciones"),
                {"estado": "leidas"},
            ),
            "No tienes notificaciones leídas.",
        )
        self.assertContains(
            self.client.get(
                reverse("lista_notificaciones"),
                {"estado": "todas"},
            ),
            "No tienes notificaciones todavía.",
        )

    def test_notification_urls_reject_absolute_and_protocol_relative_values(self):
        for value in ("https://example.test/path", "//example.test/path"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    self.create_notification(
                        self.owner,
                        key=f"invalid-{value}",
                        url_interna=value,
                    )


class NotificationRetentionTests(TestCase):
    def test_cleanup_deletes_only_read_notifications_older_than_ninety_days(self):
        user = Usuario.objects.create(correo="notification-retention@example.com")
        workspace = Workspace.objects.create(
            slug="notification-retention",
            nombre="Retención",
        )
        old_read = Notificacion.objects.create(
            usuario=user,
            workspace=workspace,
            tipo="prueba",
            titulo="Leída antigua",
            mensaje="Debe eliminarse.",
            url_interna="/workspaces/",
            leida=True,
            clave_evento="old-read",
        )
        old_unread = Notificacion.objects.create(
            usuario=user,
            workspace=workspace,
            tipo="prueba",
            titulo="No leída antigua",
            mensaje="Debe conservarse.",
            url_interna="/workspaces/",
            clave_evento="old-unread",
        )
        recent_read = Notificacion.objects.create(
            usuario=user,
            workspace=workspace,
            tipo="prueba",
            titulo="Leída reciente",
            mensaje="Debe conservarse.",
            url_interna="/workspaces/",
            leida=True,
            clave_evento="recent-read",
        )
        Notificacion.objects.filter(pk=old_read.pk).update(
            creada=timezone.now() - timedelta(days=91)
        )
        Notificacion.objects.filter(pk=old_unread.pk).update(
            creada=timezone.now() - timedelta(days=91)
        )

        self.assertEqual(limpiar_notificaciones(), 1)
        self.assertFalse(Notificacion.objects.filter(pk=old_read.pk).exists())
        self.assertTrue(Notificacion.objects.filter(pk=old_unread.pk).exists())
        self.assertTrue(Notificacion.objects.filter(pk=recent_read.pk).exists())

        output = StringIO()
        call_command("limpiar_notificaciones", stdout=output)
        self.assertIn("Notificaciones eliminadas: 0", output.getvalue())
