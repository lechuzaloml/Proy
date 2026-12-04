from users.models import AdminPlataforma
from workspaces.models import Membresia


PRIVATE_PATH_PREFIXES = (
    "/workspaces/",
    "/plataforma/",
    "/w/",
    "/notificaciones/",
)


def private_navigation(request):
    user = getattr(request, "usuario", None)
    if user is None or not request.path.startswith(PRIVATE_PATH_PREFIXES):
        return {}

    context = {
        "es_admin_plataforma": AdminPlataforma.objects.filter(
            usuario=user
        ).exists(),
        "espacios_usuario": (
            Membresia.objects.sin_alcance()
            .filter(usuario=user, estado=Membresia.Estado.ACTIVO)
            .select_related("workspace")
            .order_by("workspace__nombre")
        ),
    }
    from notifications.models import Notificacion

    context["notificaciones_no_leidas"] = (
        Notificacion.objects.de(user).filter(leida=False).count()
    )
    return context
