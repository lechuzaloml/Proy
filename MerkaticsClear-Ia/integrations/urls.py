from django.urls import path

from integrations import views


urlpatterns = [
    path(
        "w/<uuid:workspace_uid>/integraciones/",
        views.integraciones,
        name="integraciones",
    ),
    path(
        "w/<uuid:workspace_uid>/integraciones/crear/",
        views.integracion_formulario,
        name="integracion_crear",
    ),
    path(
        "w/<uuid:workspace_uid>/integraciones/<uuid:uid>/editar/",
        views.integracion_formulario,
        name="integracion_editar",
    ),
    path(
        "w/<uuid:workspace_uid>/integraciones/<uuid:uid>/estado/",
        views.cambiar_estado_integracion,
        name="integracion_estado",
    ),
    path(
        "w/<uuid:workspace_uid>/integraciones/<uuid:uid>/secreto/",
        views.regenerar_secreto_integracion,
        name="integracion_secreto",
    ),
    path(
        "w/<uuid:workspace_uid>/integraciones/<uuid:uid>/prueba/",
        views.enviar_prueba_integracion,
        name="integracion_prueba",
    ),
    path(
        "w/<uuid:workspace_uid>/integraciones/<uuid:integration_uid>/eventos/"
        "<uuid:uid>/reintentar/",
        views.reintentar_evento_integracion,
        name="integracion_reintentar_evento",
    ),
]
