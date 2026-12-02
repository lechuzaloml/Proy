# Decisiones de arquitectura — v1

## Decisión 1 — Webhooks salientes para CRM y WhatsApp

La integración con CRM y WhatsApp se resuelve con webhooks salientes firmados;
Clear-IA emite el evento y Merkatics ejecuta la acción.

Clear-IA persiste cada evento en una outbox dentro de la misma transacción que
guarda el contacto y el diagnóstico. El envío es HTTPS, firmado con HMAC-SHA256
y reintentable; Clear-IA no se conecta a APIs de CRM o WhatsApp. Merkatics
implementa el receptor, la escritura en su CRM y el flujo de WhatsApp Business.

Se limita la entrega a cinco intentos totales. Por ello, se aplican cuatro
demoras entre intentos (1 minuto, 5 minutos, 30 minutos y 2 horas); usar además
12 horas requeriría una sexta entrega y contradiría el máximo acordado.
