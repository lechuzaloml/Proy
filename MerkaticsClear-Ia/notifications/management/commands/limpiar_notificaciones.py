from django.core.management.base import BaseCommand

from notifications.services import limpiar_notificaciones


class Command(BaseCommand):
    help = "Elimina las notificaciones leídas de más de 90 días."

    def handle(self, *args, **options):
        deleted = limpiar_notificaciones()
        self.stdout.write(
            self.style.SUCCESS(f"Notificaciones eliminadas: {deleted}")
        )
