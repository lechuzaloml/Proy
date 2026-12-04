from datetime import timedelta

from django.utils import timezone

from notifications.models import Notificacion


def crear_notificaciones(
    destinatarios,
    *,
    workspace,
    tipo,
    titulo,
    mensaje,
    url_interna,
    clave_evento,
):
    for destinatario in destinatarios:
        Notificacion.objects.de(destinatario).get_or_create(
            clave_evento=clave_evento,
            defaults={
                "usuario_id": destinatario,
                "workspace": workspace,
                "tipo": tipo,
                "titulo": titulo,
                "mensaje": mensaje,
                "url_interna": url_interna,
            },
        )


def limpiar_notificaciones():
    cutoff = timezone.now() - timedelta(days=90)
    old_read = Notificacion.objects.filter(
        leida=True,
        creada__lt=cutoff,
    )
    count = old_read.count()
    old_read.delete()
    return count
