from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from integrations.constants import MAX_ATTEMPTS, RETRY_DELAYS
from integrations.delivery import entregar_evento, generar_firma
from integrations.models import EventoSaliente
from integrations.tests.support import create_integration, create_workspace
from integrations.transport import PinnedIPAdapter, _PinnedHTTPSConnection


class FakeResponse:
    def __init__(self, status_code, chunks=(b"ok",)):
        self.status_code = status_code
        self._chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def iter_content(self, chunk_size):
        return iter(self._chunks)


class OutgoingDeliveryTests(TestCase):
    def setUp(self):
        self.workspace = create_workspace()
        self.integration = create_integration(self.workspace)
        self.payload = {
            "schema_version": "1.0",
            "id_evento": "event-001",
            "tipo": "prueba.ping",
        }
        self.event = EventoSaliente.objects.para(self.workspace).create(
            integracion=self.integration,
            tipo="prueba.ping",
            payload=self.payload,
        )

    @patch("integrations.delivery.validar_ips_destino", return_value=("8.8.8.8",))
    @patch("integrations.delivery.requests.Session.post")
    def test_delivery_signs_the_exact_payload_and_succeeds(
        self,
        post,
        validate_destination,
    ):
        post.return_value = FakeResponse(204, chunks=())

        sent = entregar_evento(self.event.uid)

        self.assertTrue(sent)
        self.event.refresh_from_db()
        self.assertEqual(self.event.estado, EventoSaliente.Estado.ENVIADO)
        self.assertEqual(self.event.intentos, 1)
        self.assertEqual(self.event.ultimo_codigo_http, 204)
        kwargs = post.call_args.kwargs
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["timeout"], (0.5, 0.5))
        self.assertEqual(kwargs["data"], b'{"schema_version":"1.0","id_evento":"event-001","tipo":"prueba.ping"}')
        self.assertEqual(
            kwargs["headers"]["X-ClearIA-Signature"],
            generar_firma(
                "prueba-secreta",
                kwargs["headers"]["X-ClearIA-Timestamp"],
                kwargs["data"],
            ),
        )
        self.assertEqual(
            kwargs["headers"]["X-ClearIA-Delivery"],
            str(self.event.id_evento),
        )
        validate_destination.assert_called_once_with(
            self.integration.url_destino,
            self.integration.destino_ips,
        )

    @patch("integrations.delivery.validar_ips_destino", return_value=("8.8.8.8",))
    @patch("integrations.delivery.requests.Session.post")
    def test_delivery_failure_keeps_event_pending_and_schedules_retry(
        self,
        post,
        _validate_destination,
    ):
        post.return_value = FakeResponse(503)
        before = timezone.now()

        self.assertFalse(entregar_evento(self.event.uid))

        self.event.refresh_from_db()
        self.assertEqual(self.event.estado, EventoSaliente.Estado.PENDIENTE)
        self.assertEqual(self.event.intentos, 1)
        self.assertEqual(self.event.ultimo_codigo_http, 503)
        self.assertEqual(
            self.event.ultimo_error,
            "El destino respondió con un código no exitoso.",
        )
        self.assertGreaterEqual(
            self.event.proximo_intento,
            before + timedelta(minutes=1),
        )
        self.assertLessEqual(
            self.event.proximo_intento,
            timezone.now() + timedelta(minutes=1, seconds=1),
        )

    @patch("integrations.delivery.validar_ips_destino", return_value=("8.8.8.8",))
    @patch("integrations.delivery.requests.Session.post")
    def test_retries_reuse_event_id_and_body(self, post, _validate_destination):
        post.side_effect = [FakeResponse(500), FakeResponse(200)]

        self.assertFalse(entregar_evento(self.event.uid))
        first_call = post.call_args
        first_body = first_call.kwargs["data"]
        first_delivery_id = first_call.kwargs["headers"]["X-ClearIA-Delivery"]

        self.event.proximo_intento = None
        self.event.save(update_fields=["proximo_intento", "actualizado"])
        self.assertTrue(entregar_evento(self.event.uid))

        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args.kwargs["data"], first_body)
        self.assertEqual(
            post.call_args.kwargs["headers"]["X-ClearIA-Delivery"],
            first_delivery_id,
        )

    @patch("integrations.delivery.validar_ips_destino", return_value=("8.8.8.8",))
    @patch("integrations.delivery.requests.Session.post")
    def test_fifth_failed_delivery_marks_event_failed(
        self,
        post,
        _validate_destination,
    ):
        post.return_value = FakeResponse(500)
        self.event.intentos = MAX_ATTEMPTS - 1
        self.event.save(update_fields=["intentos", "actualizado"])

        self.assertFalse(entregar_evento(self.event.uid))

        self.event.refresh_from_db()
        self.assertEqual(self.event.estado, EventoSaliente.Estado.FALLIDO)
        self.assertEqual(self.event.intentos, MAX_ATTEMPTS)
        self.assertIsNone(self.event.proximo_intento)

    @patch("integrations.delivery.validar_ips_destino", return_value=("8.8.8.8",))
    @patch("integrations.delivery.requests.Session.post")
    def test_each_retry_uses_the_configured_spacing(self, post, _resolve):
        fixed_now = timezone.now()
        post.return_value = FakeResponse(500)

        for previous_attempts, delay in enumerate(RETRY_DELAYS[:4]):
            self.event.estado = EventoSaliente.Estado.PENDIENTE
            self.event.intentos = previous_attempts
            self.event.proximo_intento = None
            self.event.save(
                update_fields=[
                    "estado",
                    "intentos",
                    "proximo_intento",
                    "actualizado",
                ]
            )
            with patch("integrations.delivery.timezone.now", return_value=fixed_now):
                self.assertFalse(entregar_evento(self.event.uid))
            self.event.refresh_from_db()
            self.assertEqual(self.event.proximo_intento, fixed_now + delay)

    @patch("integrations.delivery.validar_ips_destino", return_value=("8.8.8.8",))
    @patch("integrations.delivery.requests.Session.post")
    def test_redirect_is_not_followed_and_is_recorded_as_failure(
        self,
        post,
        _resolve,
    ):
        post.return_value = FakeResponse(302)

        self.assertFalse(entregar_evento(self.event.uid))

        post.assert_called_once()
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.event.refresh_from_db()
        self.assertEqual(self.event.estado, EventoSaliente.Estado.PENDIENTE)
        self.assertEqual(self.event.ultimo_codigo_http, 302)

    @patch("urllib3.util.connection.create_connection")
    def test_https_transport_connects_to_the_validated_ip(self, create_connection):
        expected_socket = object()
        create_connection.return_value = expected_socket
        connection = _PinnedHTTPSConnection(
            "hooks.example.test",
            443,
            timeout=0.5,
            pinned_ip="8.8.8.8",
        )

        self.assertIs(connection._new_conn(), expected_socket)

        self.assertEqual(create_connection.call_args.args[0], ("8.8.8.8", 443))

    def test_https_adapter_pins_the_resolved_ip_on_its_pool(self):
        from requests import Request
        from requests.sessions import Session

        request = Session().prepare_request(
            Request("POST", "https://hooks.example.test/events")
        )
        adapter = PinnedIPAdapter("8.8.8.8")

        pool = adapter.get_connection_with_tls_context(request, True, {})

        self.assertEqual(pool.ConnectionCls.__name__, "_PinnedHTTPSConnection")
        self.assertEqual(pool.conn_kw["pinned_ip"], "8.8.8.8")

    @patch("integrations.delivery.requests.Session.post")
    def test_future_due_event_is_not_sent(self, post):
        self.event.proximo_intento = timezone.now() + timedelta(minutes=5)
        self.event.save(update_fields=["proximo_intento", "actualizado"])

        self.assertFalse(entregar_evento(self.event.uid))
        post.assert_not_called()
        self.event.refresh_from_db()
        self.assertEqual(self.event.intentos, 0)

    @patch("integrations.delivery.requests.Session.post")
    def test_inactive_integration_keeps_pending_event_without_attempt(self, post):
        self.integration.activa = False
        self.integration.save(update_fields=["activa", "actualizado"])

        self.assertFalse(entregar_evento(self.event.uid))

        post.assert_not_called()
        self.event.refresh_from_db()
        self.assertEqual(self.event.intentos, 0)
        self.assertEqual(self.event.estado, EventoSaliente.Estado.PENDIENTE)

    @patch("integrations.delivery.validar_ips_destino", return_value=("8.8.8.8",))
    @patch("integrations.delivery.requests.Session.post")
    def test_already_sent_event_is_idempotent(self, post, _resolve):
        post.return_value = FakeResponse(204, chunks=())

        self.assertTrue(entregar_evento(self.event.uid))
        self.assertFalse(entregar_evento(self.event.uid))

        self.assertEqual(post.call_count, 1)
