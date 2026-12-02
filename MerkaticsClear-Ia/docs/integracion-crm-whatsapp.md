# Integración con CRM y WhatsApp de Merkatics

## Alcance

Clear-IA es únicamente el emisor de webhooks HTTPS salientes firmados. No se
conecta a un CRM real ni a WhatsApp, no crea contactos en el CRM y no dispara
mensajes. Merkatics debe implementar el receptor, la sincronización con el CRM
y el flujo de WhatsApp Business. El consentimiento y las plantillas de
WhatsApp Business los gestiona Merkatics conforme a sus políticas.

La integración entrega eventos v1 con `schema_version: "1.0"`. Cada integración
se configura en el espacio de trabajo, tiene un secreto propio y admite hasta
tres destinos por empresa. Solo los eventos habilitados y contactos con
consentimiento registrado se ponen en cola. Las demostraciones y vistas previas
no crean eventos.

## Eventos disponibles

- `contacto.creado`: contacto y diagnóstico almacenados por un envío público
  real.
- `diagnostico.completado`: diagnóstico almacenado por un envío público real.
- `contacto.estado_actualizado`: cambió el estado del contacto desde el panel.
- `prueba.ping`: prueba manual sin datos personales; `contacto` y `diagnostico`
  son `null`.

Los dos primeros eventos se crean en la misma transacción de base de datos que
guarda el contacto y el diagnóstico. Después del commit, Clear-IA intenta una
entrega breve; si el destino no responde, los registros permanecen en la outbox
y el prospecto igualmente obtiene su resultado. Los reintentos se ejecutan por
el cron protegido o manualmente desde Integraciones.

## Contrato JSON

Un evento real con puntuación tiene esta forma:

```json
{
  "schema_version": "1.0",
  "id_evento": "e956f60d-20cb-40e1-a999-9432a9f4b4bf",
  "tipo": "diagnostico.completado",
  "creado_en": "2026-11-29T18:30:18.839000-07:00",
  "workspace": {
    "slug": "empresa-ejemplo",
    "nombre": "Empresa Ejemplo"
  },
  "contacto": {
    "uid": "d07e9757-f504-4d7e-8a8b-03f55492c21c",
    "nombre": "Nombre de ejemplo",
    "correo": "contacto@example.com",
    "telefono": "+525555010101",
    "estado": "nuevo",
    "origen": "cuestionario-publico",
    "consentimiento": {
      "aceptado": true,
      "version": "aviso-v1",
      "fecha": "2026-11-29T18:25:00-07:00"
    }
  },
  "diagnostico": {
    "uid": "6f3a5ab8-2c2e-40be-b076-877a9eaafc61",
    "cuestionario": {
      "uid": "7ff01b7c-a0f8-49f4-a4bd-1a9d322a6b27",
      "nombre": "Diagnóstico comercial"
    },
    "version": 2,
    "completado_en": "2026-11-29T18:30:18.839000-07:00",
    "segmento": "prioridad-alta",
    "porcentaje": 82
  },
  "accion_sugerida": {
    "accion": "iniciar_seguimiento",
    "etiqueta": "Prioridad alta"
  }
}
```

`segmento` y `porcentaje` solo aparecen si el cuestionario tiene
`usa_scoring: true`; `accion_sugerida` será `null` si no hay mapeo para ese
segmento. Para cuestionarios sin puntuación, el objeto `diagnostico` conserva
`uid`, `cuestionario`, `version` y `completado_en`, pero omite puntuación y
segmento.

El cuerpo no contiene respuestas abiertas ni cerradas, respuestas del
cuestionario, resultados de diagnóstico ni puntajes por dimensión. No se debe
inferir ni reconstruir esa información desde otro sistema.

Un `prueba.ping` usa el mismo sobre de evento y workspace, pero contiene:

```json
{
  "schema_version": "1.0",
  "id_evento": "b741b0ec-93d6-4d5e-a18c-c9f1fb414d80",
  "tipo": "prueba.ping",
  "creado_en": "2026-11-29T18:30:18.839000-07:00",
  "workspace": {
    "slug": "empresa-ejemplo",
    "nombre": "Empresa Ejemplo"
  },
  "contacto": null,
  "diagnostico": null,
  "accion_sugerida": null
}
```

## Cabeceras y firma

Cada intento contiene:

| Cabecera | Valor |
|---|---|
| `Content-Type` | `application/json` |
| `User-Agent` | `ClearIA-Webhooks/1.0` |
| `X-ClearIA-Event` | Tipo del evento, por ejemplo `diagnostico.completado` |
| `X-ClearIA-Delivery` | UUID estable `id_evento` |
| `X-ClearIA-Timestamp` | Segundos Unix del intento actual |
| `X-ClearIA-Signature` | `v1=` seguido del HMAC-SHA256 hexadecimal |

La firma se calcula sobre los bytes del cuerpo HTTP sin modificar:

```text
HMAC-SHA256(secreto, timestamp + "." + cuerpo_crudo)
```

Ejemplo de verificación en Python:

```python
import hashlib
import hmac

def verificar_firma(secret, timestamp, raw_body, received):
    signed = timestamp.encode("ascii") + b"." + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    expected = f"v1={digest}"
    return hmac.compare_digest(expected, received)
```

Ejemplo de verificación en Node.js:

```javascript
const crypto = require("node:crypto");

function verificarFirma(secret, timestamp, rawBody, received) {
  const digest = crypto
    .createHmac("sha256", secret)
    .update(`${timestamp}.`, "ascii")
    .update(rawBody)
    .digest("hex");
  const expected = Buffer.from(`v1=${digest}`, "ascii");
  const actual = Buffer.from(received, "ascii");
  return actual.length === expected.length &&
    crypto.timingSafeEqual(actual, expected);
}
```

Verifiquen también que el timestamp tenga una antigüedad razonable, y comparen
`X-ClearIA-Event` y `X-ClearIA-Delivery` con `tipo` e `id_evento` del JSON. El
secreto se muestra una sola vez al crear o regenerar la integración. Guárdenlo
en el gestor de secretos del receptor; no lo incluyan en logs.

## Entrega, reintentos e idempotencia

- Se hacen como máximo cinco entregas por evento, incluida la primera.
- Tras los fallos de los intentos 1–4, el siguiente intento se programa con
  demoras de 1 minuto, 5 minutos, 30 minutos y 2 horas, respectivamente. El
  intento 5 fallido pasa a `fallido`. La demora adicional de 12 horas no se usa
  porque excedería el máximo de cinco entregas acordado.
- Los errores guardados son mensajes breves y saneados; no contienen el cuerpo
  de respuesta del receptor ni el secreto.
- Al guardar el destino se resuelven y validan todas sus direcciones; los
  intentos posteriores conectan a una de esas IP fijadas, manteniendo el nombre
  original para validar TLS y evitar que un cambio DNS redirija a una red
  privada.
- El cron de Vercel llama a `/cron/procesar-eventos-salida/` cada minuto.
  La ruta exige `Authorization: Bearer <CRON_SECRET>`. También puede ejecutarse
  localmente con `py manage.py procesar_eventos_salida --limite 50`.
- Desde el panel, un administrador o propietario puede reintentar un evento
  `fallido`.
- Los reintentos mantienen el mismo `id_evento` y los mismos bytes del cuerpo.
  El timestamp y la firma corresponden al intento, por lo que la firma cambia.
- El receptor debe guardar `id_evento` y procesar cada identificador una sola
  vez. Si llega repetido, debe responder éxito sin volver a crear el contacto
  ni repetir la acción.
- `schema_version` permite versionar el contrato; cambios incompatibles deben
  usar una nueva versión en lugar de reinterpretar `1.0`.

## Requisitos para Merkatics

Merkatics debe proporcionar y acordar:

1. Endpoint HTTPS receptor y entorno de pruebas alcanzable desde Clear-IA.
2. Verificación HMAC con el secreto proporcionado por la integración, control
   de timestamp y respuesta HTTP 2xx únicamente tras aceptar el evento.
3. Persistencia idempotente por `id_evento` y formato final requerido por el
   CRM.
4. Creación o actualización del contacto en el CRM usando `contacto.uid` como
   referencia de origen y los datos de consentimiento recibidos.
5. Flujo de WhatsApp Business que interprete `accion_sugerida.accion` y
   `accion_sugerida.etiqueta`, con sus reglas de elegibilidad, plantillas y
   ventanas de conversación.
6. Textos legales, retención, autenticación adicional que el endpoint requiera
   y una persona de contacto para coordinar pruebas.

Clear-IA no invoca servicios de Merkatics, no ejecuta acciones de CRM o
WhatsApp, y no envía puntajes ni segmentos al prospecto.
