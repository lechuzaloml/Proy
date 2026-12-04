from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_GET, require_POST

from notifications.models import Notificacion


ESTADOS_NOTIFICACION = {"no_leidas", "leidas", "todas"}
ESTADO_NOTIFICACION_PREDETERMINADO = "no_leidas"


def _require_usuario(request):
    if request.usuario is None:
        return None
    return request.usuario


def _estado_notificacion(value):
    if value in ESTADOS_NOTIFICACION:
        return value
    return ESTADO_NOTIFICACION_PREDETERMINADO


def _url_lista_notificaciones(estado):
    query = urlencode({"estado": _estado_notificacion(estado)})
    return f"{reverse('lista_notificaciones')}?{query}"


@require_GET
def lista_notificaciones(request):
    usuario = _require_usuario(request)
    if usuario is None:
        return redirect(f"{reverse('acceso')}?next={reverse('lista_notificaciones')}")

    estado = _estado_notificacion(request.GET.get("estado"))
    notificaciones_usuario = Notificacion.objects.de(usuario)
    conteos = notificaciones_usuario.aggregate(
        no_leidas=Count("pk", filter=Q(leida=False)),
        leidas=Count("pk", filter=Q(leida=True)),
        todas=Count("pk"),
    )
    notificaciones = notificaciones_usuario.select_related("workspace")
    if estado == "no_leidas":
        notificaciones = notificaciones.filter(leida=False)
    elif estado == "leidas":
        notificaciones = notificaciones.filter(leida=True)

    pagina = Paginator(notificaciones, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "notifications/lista.html",
        {
            "notificaciones": pagina,
            "estado": estado,
            "conteos_notificaciones": conteos,
            "nav_active": "notificaciones",
        },
    )


@require_GET
def abrir_notificacion(request, uid):
    usuario = _require_usuario(request)
    if usuario is None:
        return redirect(
            f"{reverse('acceso')}?next={reverse('abrir_notificacion', args=[uid])}"
        )
    notificacion = get_object_or_404(
        Notificacion.objects.de(usuario),
        uid=uid,
    )
    if not notificacion.leida:
        notificacion.leida = True
        notificacion.save(update_fields=["leida"])
    return redirect(notificacion.url_interna)


@require_POST
def marcar_todas_leidas(request):
    usuario = _require_usuario(request)
    if usuario is None:
        return redirect(
            f"{reverse('acceso')}?next={reverse('lista_notificaciones')}"
        )
    estado = _estado_notificacion(request.POST.get("estado"))
    Notificacion.objects.de(usuario).filter(leida=False).update(leida=True)
    messages.success(request, "Notificaciones marcadas como leídas.")
    return redirect(_url_lista_notificaciones(estado))


@require_POST
def marcar_notificacion_no_leida(request, uid):
    usuario = _require_usuario(request)
    if usuario is None:
        return redirect(
            f"{reverse('acceso')}?next={reverse('lista_notificaciones')}"
        )
    estado = _estado_notificacion(request.POST.get("estado"))
    notificacion = get_object_or_404(
        Notificacion.objects.de(usuario),
        uid=uid,
    )
    if notificacion.leida:
        notificacion.leida = False
        notificacion.save(update_fields=["leida"])
    messages.success(request, "La notificación se marcó como no leída.")
    return redirect(_url_lista_notificaciones(estado))
