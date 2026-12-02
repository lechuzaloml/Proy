import uuid

from django.core.exceptions import ValidationError
from django.db import models

from core.models import WorkspaceScopedModel
from integrations.constants import EVENT_CHOICES


class IntegracionSaliente(WorkspaceScopedModel):
    nombre = models.CharField(max_length=100)
    url_destino = models.URLField(max_length=2048)
    destino_ips = models.JSONField(default=list)
    secreto_cifrado = models.TextField()
    activa = models.BooleanField(default=True)
    eventos_habilitados = models.JSONField(default=list)
    mapeo_segmentos = models.JSONField(default=dict)
    creada_por = models.ForeignKey(
        "users.Usuario",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="integraciones_salientes_creadas",
    )

    class Meta:
        ordering = ["nombre", "creado"]

    def __str__(self):
        return self.nombre


class EventoSaliente(WorkspaceScopedModel):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        ENVIADO = "enviado", "Enviado"
        FALLIDO = "fallido", "Fallido"

    integracion = models.ForeignKey(
        IntegracionSaliente,
        on_delete=models.CASCADE,
        related_name="eventos",
    )
    tipo = models.CharField(max_length=40, choices=EVENT_CHOICES)
    id_evento = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    payload = models.JSONField()
    estado = models.CharField(
        max_length=10,
        choices=Estado.choices,
        default=Estado.PENDIENTE,
    )
    intentos = models.PositiveSmallIntegerField(default=0)
    proximo_intento = models.DateTimeField(null=True, blank=True)
    ultimo_codigo_http = models.PositiveSmallIntegerField(null=True, blank=True)
    ultimo_error = models.CharField(
        max_length=240,
        blank=True,
    )
    enviado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-creado"]
        indexes = [
            models.Index(
                fields=["estado", "proximo_intento", "creado"],
                name="outgoing_event_due_idx",
            )
        ]

    def clean(self):
        if (
            self.workspace_id
            and self.integracion_id
            and self.integracion.workspace_id != self.workspace_id
        ):
            raise ValidationError(
                {"integracion": "La integración debe pertenecer al mismo espacio."}
            )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.tipo} · {self.id_evento}"
