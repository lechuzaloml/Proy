from django.core.management.base import BaseCommand, CommandError

from integrations.constants import MAX_BATCH_SIZE
from integrations.services import procesar_lote


class Command(BaseCommand):
    help = "Procesa un lote limitado de eventos salientes pendientes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limite",
            type=int,
            default=50,
            help=f"Máximo de eventos a procesar (1-{MAX_BATCH_SIZE}).",
        )

    def handle(self, *args, **options):
        limit = options["limite"]
        if not 1 <= limit <= MAX_BATCH_SIZE:
            raise CommandError(
                f"--limite debe estar entre 1 y {MAX_BATCH_SIZE}."
            )
        result = procesar_lote(limit)
        self.stdout.write(
            f"Eventos procesados: {result['procesados']}; enviados: {result['enviados']}."
        )
