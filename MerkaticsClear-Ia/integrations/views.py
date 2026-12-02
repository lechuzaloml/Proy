import secrets

from django.contrib import messages
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_GET,
    require_POST,
    require_http_methods,
)

from core.workspace_access import obtener_workspace_y_membresia, usuario_requerido
from integrations.forms import IntegracionSalienteForm
from integrations.models import EventoSaliente, IntegracionSaliente
from integrations.services import (
    MAX_INTEGRATIONS_PER_WORKSPACE,
    crear_integracion,
    procesar_lote,
    regenerar_secreto,
    registrar_evento_ping,
    reintentar_evento,
)
from workspaces.models import Membresia, Workspace
from workspaces.permisos import tiene_permiso


PAGE_SIZE = 20
MAX_CRON_BATCH_SIZE = 100
ADMIN_ROLES = {Membresia.Rol.PROPIETARIO, Membresia.Rol.ADMIN}


def _obtener_contexto(request, workspace_uid):
    workspace, membership = obtener_workspace_y_membresia(request, workspace_uid)
    if membership.rol not in ADMIN_ROLES:
        raise Http404
    return workspace, membership


def _contexto_navegacion(workspace, membership):
    return {
        "workspace": workspace,
        "membresia": membership,
        "nav_active": "integraciones",
        "puede_ver_resumen": True,
        "puede_ver_leads": tiene_permiso(membership, "ver_leads"),
        "puede_ver_cuestionarios": (
            tiene_permiso(membership, "editar_cuestionarios")
            or tiene_permiso(membership, "publicar_cuestionarios")
        ),
        "puede_editar_cuestionarios": tiene_permiso(
            membership, "editar_cuestionarios"
        ),
        "puede_administrar_miembros": membership.rol in ADMIN_ROLES,
        "puede_administrar_integraciones": True,
        "footer_compact": False,
    }


def _render_lista(request, workspace, membership, *, secret_once=None):
    integrations = IntegracionSaliente.objects.para(workspace)
    event_query = (
        EventoSaliente.objects.para(workspace)
        .filter(integracion__in=integrations)
        .select_related("integracion")
        .order_by("-creado")
    )
    paginator = Paginator(event_query, PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("pagina"))
    context = {
        **_contexto_navegacion(workspace, membership),
        "integraciones": integrations,
        "page_obj": page_obj,
        "puede_crear": integrations.count() < MAX_INTEGRATIONS_PER_WORKSPACE,
        "limite_integraciones": MAX_INTEGRATIONS_PER_WORKSPACE,
        "secret_once": secret_once,
    }
    return render(request, "integrations/lista.html", context)


@usuario_requerido
@never_cache
@require_GET
def integraciones(request, workspace_uid):
    workspace, membership = _obtener_contexto(request, workspace_uid)
    return _render_lista(request, workspace, membership)


@usuario_requerido
@never_cache
@require_http_methods(["GET", "POST"])
def integracion_formulario(request, workspace_uid, uid=None):
    workspace, membership = _obtener_contexto(request, workspace_uid)
    integration = None
    if uid is not None:
        integration = get_object_or_404(
            IntegracionSaliente.objects.para(workspace),
            uid=uid,
        )

    form = IntegracionSalienteForm(
        request.POST or None,
        instance=integration,
    )
    if request.method == "POST" and form.is_valid():
        if integration is None:
            with transaction.atomic():
                locked_workspace = Workspace.objects.select_for_update().get(
                    pk=workspace.pk
                )
                try:
                    integration, secret_once = crear_integracion(
                        locked_workspace,
                        usuario=request.usuario,
                        nombre=form.cleaned_data["nombre"],
                        url_destino=form.cleaned_data["url_destino"],
                        destino_ips=list(form.resolved_ips),
                        activa=form.cleaned_data["activa"],
                        eventos_habilitados=form.cleaned_data["eventos_habilitados"],
                        mapeo_segmentos=form.cleaned_data[
                            "mapeo_segmentos_json"
                        ],
                    )
                except ValidationError as error:
                    form.add_error(None, error)
                    secret_once = None
            if secret_once:
                context = {
                    **_contexto_navegacion(workspace, membership),
                    "form": IntegracionSalienteForm(instance=integration),
                    "integration": integration,
                    "secret_once": secret_once,
                }
                return render(
                    request,
                    "integrations/formulario.html",
                    context,
                )
        else:
            with transaction.atomic():
                form.save()
            messages.success(request, "Integración actualizada.")
            return redirect("integraciones", workspace_uid=workspace.uid)

    context = {
        **_contexto_navegacion(workspace, membership),
        "form": form,
        "integration": integration,
        "secret_once": None,
    }
    return render(request, "integrations/formulario.html", context)


@usuario_requerido
@require_POST
def cambiar_estado_integracion(request, workspace_uid, uid):
    workspace, _membership = _obtener_contexto(request, workspace_uid)
    with transaction.atomic():
        integration = get_object_or_404(
            IntegracionSaliente.objects.para(workspace)
            .select_for_update(),
            uid=uid,
        )
        integration.activa = not integration.activa
        integration.save(update_fields=["activa", "actualizado"])
    messages.success(
        request,
        "Integración activada." if integration.activa else "Integración desactivada.",
    )
    return redirect("integraciones", workspace_uid=workspace.uid)


@usuario_requerido
@never_cache
@require_POST
def regenerar_secreto_integracion(request, workspace_uid, uid):
    workspace, membership = _obtener_contexto(request, workspace_uid)
    with transaction.atomic():
        integration = get_object_or_404(
            IntegracionSaliente.objects.para(workspace).select_for_update(),
            uid=uid,
        )
        secret_once = regenerar_secreto(integration)
    return _render_lista(
        request,
        workspace,
        membership,
        secret_once={"nombre": integration.nombre, "valor": secret_once},
    )


@usuario_requerido
@require_POST
def enviar_prueba_integracion(request, workspace_uid, uid):
    workspace, _membership = _obtener_contexto(request, workspace_uid)
    with transaction.atomic():
        integration = get_object_or_404(
            IntegracionSaliente.objects.para(workspace).select_for_update(),
            uid=uid,
        )
        try:
            registrar_evento_ping(integration)
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
            return redirect("integraciones", workspace_uid=workspace.uid)
    messages.success(request, "Evento de prueba agregado a la cola de envío.")
    return redirect("integraciones", workspace_uid=workspace.uid)


@usuario_requerido
@require_POST
def reintentar_evento_integracion(request, workspace_uid, integration_uid, uid):
    workspace, _membership = _obtener_contexto(request, workspace_uid)
    with transaction.atomic():
        integration = get_object_or_404(
            IntegracionSaliente.objects.para(workspace),
            uid=integration_uid,
        )
        event = get_object_or_404(
            EventoSaliente.objects.para(workspace)
            .select_for_update()
            .filter(integracion=integration),
            uid=uid,
        )
        try:
            reintentar_evento(event)
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
            return redirect("integraciones", workspace_uid=workspace.uid)
    messages.success(request, "El evento se volvió a poner en cola.")
    return redirect("integraciones", workspace_uid=workspace.uid)


@require_GET
def procesar_eventos_cron(request):
    configured_secret = settings.CRON_SECRET
    authorization = request.headers.get("Authorization", "")
    supplied_secret = authorization.removeprefix("Bearer ").strip()
    if not configured_secret or not secrets.compare_digest(
        supplied_secret, configured_secret
    ):
        return HttpResponse("No autorizado.", status=403)
    try:
        limit = int(request.GET.get("limite", "50"))
    except ValueError:
        return HttpResponse("El límite debe ser un entero.", status=400)
    if not 1 <= limit <= MAX_CRON_BATCH_SIZE:
        return HttpResponse(
            f"El límite debe estar entre 1 y {MAX_CRON_BATCH_SIZE}.",
            status=400,
        )
    return JsonResponse(procesar_lote(limit))
