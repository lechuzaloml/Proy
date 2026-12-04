from django.urls import path

from notifications import views


urlpatterns = [
    path("", views.lista_notificaciones, name="lista_notificaciones"),
    path(
        "<uuid:uid>/marcar-no-leida/",
        views.marcar_notificacion_no_leida,
        name="marcar_notificacion_no_leida",
    ),
    path("<uuid:uid>/", views.abrir_notificacion, name="abrir_notificacion"),
    path("marcar-todas-leidas/", views.marcar_todas_leidas, name="marcar_todas_leidas"),
]
