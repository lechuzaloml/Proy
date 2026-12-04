import uuid
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.db import models


def validate_internal_path(value):
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or value.startswith("//")
    ):
        raise ValidationError("La URL de notificación debe ser una ruta interna.")
    if "\\" in value or any(ord(character) < 32 for character in value):
        raise ValidationError("La ruta interna contiene caracteres no válidos.")
    try:
        parsed = urlsplit(value)
    except ValueError as error:
        raise ValidationError("La ruta interna no es válida.") from error
    if parsed.scheme or parsed.netloc:
        raise ValidationError("La URL de notificación no puede ser absoluta.")


class NotificacionManager(models.Manager):
    def de(self, usuario):
        return self.get_queryset().filter(usuario=usuario)


class Notificacion(models.Model):
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    usuario = models.ForeignKey(
        "users.Usuario",
        on_delete=models.CASCADE,
        related_name="notificaciones",
    )
    workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notificaciones",
    )
    tipo = models.CharField(max_length=40)
    titulo = models.CharField(max_length=250)
    mensaje = models.TextField()
    url_interna = models.CharField(
        max_length=500,
        validators=[validate_internal_path],
    )
    leida = models.BooleanField(default=False)
    creada = models.DateTimeField(auto_now_add=True)
    clave_evento = models.CharField(max_length=120)

    objects = NotificacionManager()

    class Meta:
        ordering = ["-creada", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["usuario", "clave_evento"],
                name="uniq_notification_event_per_user",
            )
        ]
        indexes = [
            models.Index(
                fields=["usuario", "leida", "-creada"],
                name="notif_user_read_created_idx",
            )
        ]

    def save(self, *args, **kwargs):
        validate_internal_path(self.url_interna)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.titulo} · {self.usuario}"
