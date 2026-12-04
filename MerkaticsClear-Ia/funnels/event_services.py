from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from funnels.models import Cuestionario, Popup
from notifications.services import crear_notificaciones
from users.models import AdminPlataforma
from workspaces.models import Membresia, Workspace


class ErrorPopup(ValueError):
    def __init__(self, message="", field_errors=None):
        self.field_errors = field_errors or {}
        super().__init__(message)


@transaction.atomic
def guardar_popup(workspace, popup_uid, form, action):
    locked_workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
    if locked_workspace.estado != Workspace.Estado.ACTIVA:
        raise ErrorPopup("La empresa debe estar activa para editar su evento.")
    popup = (
        Popup.objects.para(locked_workspace)
        .select_for_update()
        .filter(uid=popup_uid)
        .first()
        if popup_uid
        else None
    )
    if popup_uid and popup is None:
        raise ErrorPopup("El evento no pertenece a esta empresa.")

    if action == "volver_borrador":
        if popup is None:
            raise ErrorPopup("No hay un evento que pueda volver a borrador.")
        popup.estado = Popup.Estado.BORRADOR
        popup.save(update_fields=["estado", "actualizado"])
        return popup

    estado_anterior = popup.estado if popup is not None else Popup.Estado.BORRADOR
    if popup is None:
        popup = form.instance
    else:
        for field in (
            "titulo",
            "insignia",
            "resumen",
            "imagen_url",
            "nota_para_revision",
            "fecha_evento",
            "anfitrion_nombre",
            "anfitrion_foto_url",
            "cuestionario",
        ):
            setattr(popup, field, form.cleaned_data[field])
        form.instance = popup
    popup.workspace = locked_workspace
    popup = form.save(commit=False)
    popup.workspace = locked_workspace
    if action == "revision":
        popup.estado = Popup.Estado.PENDIENTE
    elif popup.estado == Popup.Estado.PUBLICADO:
        popup.estado = Popup.Estado.PENDIENTE
    else:
        popup.estado = Popup.Estado.BORRADOR
    try:
        popup.full_clean()
    except ValidationError as error:
        if hasattr(error, "error_dict"):
            field_errors = {
                field: [
                    message
                    for item in field_errors
                    for message in item.messages
                ]
                for field, field_errors in error.error_dict.items()
            }
            raise ErrorPopup(field_errors=field_errors) from error
        raise ErrorPopup(str(error)) from error
    popup.save()
    if (
        popup.estado == Popup.Estado.PENDIENTE
        and estado_anterior != Popup.Estado.PENDIENTE
    ):
        _notificar_revision_popup(popup)
    return popup


@transaction.atomic
def moderar_popup(
    popup_uid,
    action,
    *,
    motivo_rechazo="",
    usuario=None,
):
    popup = (
        Popup.objects.sin_alcance()
        .select_for_update()
        .select_related("workspace", "cuestionario")
        .filter(uid=popup_uid)
        .first()
    )
    if popup is None:
        raise ErrorPopup("El evento ya no está disponible.")
    update_fields = ["estado", "actualizado"]
    now = timezone.now()
    if action == "aprobar":
        if popup.estado != Popup.Estado.PENDIENTE:
            raise ErrorPopup("Solo se pueden aprobar eventos pendientes.")
        if usuario is None:
            raise ErrorPopup("No se pudo identificar al administrador de plataforma.")
        if popup.workspace.estado != Workspace.Estado.ACTIVA:
            raise ErrorPopup("No se puede aprobar un evento de una empresa inactiva.")
        if (
            popup.cuestionario is None
            or popup.cuestionario.estado != Cuestionario.Estado.PUBLICADO
        ):
            raise ErrorPopup("El evento requiere un cuestionario publicado.")
        popup.estado = Popup.Estado.PUBLICADO
        popup.motivo_revision = ""
        popup.revisado_por = usuario
        popup.revisado_en = now
        update_fields.extend(
            ["motivo_revision", "revisado_por", "revisado_en"]
        )
        try:
            popup.full_clean()
        except ValidationError as error:
            raise ErrorPopup(" ".join(error.messages)) from error
    elif action == "rechazar":
        if popup.estado != Popup.Estado.PENDIENTE:
            raise ErrorPopup("Solo se pueden rechazar eventos pendientes.")
        _validar_motivo_revision(motivo_rechazo)
        if usuario is None:
            raise ErrorPopup("No se pudo identificar al administrador de plataforma.")
        popup.estado = Popup.Estado.RECHAZADO
        popup.motivo_rechazo = motivo_rechazo
        popup.rechazado_por = usuario
        popup.rechazado_en = now
        popup.motivo_revision = motivo_rechazo
        popup.revisado_por = usuario
        popup.revisado_en = now
        update_fields.extend(
            [
                "motivo_rechazo",
                "rechazado_por",
                "rechazado_en",
                "motivo_revision",
                "revisado_por",
                "revisado_en",
            ]
        )
    elif action == "despublicar":
        if popup.estado != Popup.Estado.PUBLICADO:
            raise ErrorPopup("Solo se pueden despublicar eventos publicados.")
        _validar_motivo_revision(motivo_rechazo)
        if usuario is None:
            raise ErrorPopup("No se pudo identificar al administrador de plataforma.")
        popup.estado = Popup.Estado.BORRADOR
        popup.motivo_revision = motivo_rechazo
        popup.revisado_por = usuario
        popup.revisado_en = now
        update_fields.extend(
            ["motivo_revision", "revisado_por", "revisado_en"]
        )
    else:
        raise ErrorPopup("La acción solicitada no es válida.")
    popup.save(update_fields=update_fields)
    _notificar_empresa_popup(popup, action, now)
    return popup


def _validar_motivo_revision(motivo):
    if not isinstance(motivo, str) or len(motivo.strip()) < 10:
        raise ErrorPopup(
            "Escribe el motivo del rechazo. Debe tener al menos 10 caracteres."
        )
    if len(motivo) > 500:
        raise ErrorPopup("El motivo admite hasta 500 caracteres.")


def _notificar_revision_popup(popup):
    recipients = list(
        AdminPlataforma.objects.filter(usuario__activo=True)
        .values_list("usuario", flat=True)
    )
    mensaje = f"{popup.workspace.nombre} envió “{popup.titulo}” a revisión."
    if popup.nota_para_revision:
        mensaje = f"{mensaje} Nota para el revisor: {popup.nota_para_revision}"
    crear_notificaciones(
        recipients,
        workspace=popup.workspace,
        tipo="popup_revision",
        titulo="Evento pendiente de revisión",
        mensaje=mensaje,
        url_interna=(
            reverse("consola_plataforma")
            + f"#platform-event-{popup.uid}"
        ),
        clave_evento=(
            f"popup:{popup.uid}:revision:{popup.actualizado.isoformat()}"
        ),
    )


def _notificar_empresa_popup(popup, action, now):
    recipients = list(
        Membresia.objects.para(popup.workspace)
        .filter(
            estado=Membresia.Estado.ACTIVO,
            rol__in=[Membresia.Rol.PROPIETARIO, Membresia.Rol.ADMIN],
            usuario__isnull=False,
            usuario__activo=True,
        )
        .values_list("usuario", flat=True)
        .distinct()
    )
    labels = {
        "aprobar": ("popup_aprobado", "Evento aprobado"),
        "rechazar": ("popup_rechazado", "Evento rechazado"),
        "despublicar": ("popup_despublicado", "Evento despublicado"),
    }
    tipo, titulo = labels[action]
    decision_text = {
        "aprobar": "La plataforma aprobó",
        "rechazar": "La plataforma rechazó",
        "despublicar": "La plataforma despublicó",
    }[action]
    mensaje = f"{decision_text} “{popup.titulo}” de {popup.workspace.nombre}."
    if action != "aprobar" and popup.motivo_revision:
        mensaje = f"{mensaje} Motivo: {popup.motivo_revision}"
    crear_notificaciones(
        recipients,
        workspace=popup.workspace,
        tipo=tipo,
        titulo=titulo,
        mensaje=mensaje,
        url_interna=reverse("mi_evento", args=[popup.workspace.uid]),
        clave_evento=(
            f"popup:{popup.uid}:{action}:{now.isoformat()}"
        ),
    )


def eventos_publicos():
    return (
        Popup.objects.sin_alcance()
        .filter(
            estado=Popup.Estado.PUBLICADO,
            vence_en__gt=timezone.now(),
            workspace__estado=Workspace.Estado.ACTIVA,
            cuestionario__estado=Cuestionario.Estado.PUBLICADO,
        )
        .select_related("workspace", "cuestionario")
        .order_by("fecha_evento", "actualizado")[:10]
    )
