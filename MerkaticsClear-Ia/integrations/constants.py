from datetime import timedelta


EVENT_TYPES = (
    "contacto.creado",
    "diagnostico.completado",
    "contacto.estado_actualizado",
    "prueba.ping",
)
EVENT_CHOICES = tuple((event_type, event_type) for event_type in EVENT_TYPES)
MAX_MAPPING_BYTES = 16_384
MAX_PAYLOAD_BYTES = 65_536
MAX_RESPONSE_BYTES = 16_384
MAX_ATTEMPTS = 5
RETRY_DELAYS = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=12),
)
CONNECT_TIMEOUT_SECONDS = 0.5
READ_TIMEOUT_SECONDS = 0.5
MAX_BATCH_SIZE = 100
