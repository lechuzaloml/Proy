# Merkatics2Django

Port Django del catálogo de cuestionarios, los flujos públicos y el panel de
contactos de Clear-IA. Las configuraciones fuente permanecen en
`Proy/templates` y `Proy/spec/Ejemplos`; este proyecto no modifica esas
carpetas.

## Preparación local

Desde `Merkatics2Django`:

1. Instala las dependencias existentes:

   ```powershell
   py -m pip install -r requirements.txt
   ```

2. Copia `.env.example` a `.env` y configura `SECRET_KEY`, las credenciales
   `MYSQL_*` de una base de desarrollo, y las claves de Stripe Sandbox:
   `STRIPE_SECRET_KEY` (debe comenzar con `sk_test_`), `STRIPE_PRICE_ID` y
   `STRIPE_WEBHOOK_SECRET`. Nunca uses una clave `sk_live_`: Django se niega a
   iniciar con ella. `STRIPE_PRICE_ID_INICIAL`, `STRIPE_PRICE_ID_PRO` y
   `STRIPE_PRICE_ID_AVANZADO` son opcionales; sin ellos, los tres planes usan
   el único precio de prueba configurado en `STRIPE_PRICE_ID`. No guardes
   secretos en el repositorio.
   Genera también `INTEGRATIONS_ENCRYPTION_KEY` y guárdala solo en `.env`:

   ```powershell
   py -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   Conserva una copia segura y estable de esta clave: sin ella no se pueden
   descifrar los secretos cifrados de las integraciones existentes.
3. Aplica las migraciones a la base configurada:

   ```powershell
   py manage.py migrate
   ```

4. Carga o actualiza el catálogo desde las carpetas fuente hermanas del
   proyecto:

   ```powershell
   py manage.py cargar_plantillas
   ```

   El comando es idempotente. Carga ocho templates, tres casos de referencia y
   el diagnóstico publicado del workspace interno `clearia`. También asegura
   que cada administrador de plataforma tenga allí una membresía de propietario
   con todos los permisos.
5. Si necesitas crear la cuenta de plataforma inicial:

   ```powershell
   py manage.py crear_admin_plataforma admin@example.com
   ```

   Para reparar o asegurar solamente la membresía de Clear-IA sin volver a
   cargar plantillas ni diagnósticos:

   ```powershell
   py manage.py asegurar_espacio_clearia admin@example.com
   ```

   Se puede omitir el correo para asegurar las membresías de todas las cuentas
   `AdminPlataforma`. Este acceso solo habilita el workspace interno Clear-IA;
   no da acceso a contactos de otras empresas.
6. Inicia Django:

   ```powershell
   py manage.py runserver
   ```

## Rutas principales

- `/`: portada de Clear-IA.
- `/diagnostico/`: diagnóstico inicial del workspace interno.
- `/planes/`: planes recomendados según el diagnóstico.
- `/suscripcion/?plan=<plan>`: alta de empresa y Checkout de Stripe Sandbox.
- `/suscripcion/webhook/`: recepción de eventos Stripe con firma verificada e
  idempotencia.
- `/biblioteca/`: templates y casos de referencia. Los templates se pueden
  probar sin guardar datos; con membresía activa y permiso
  `editar_cuestionarios`, se pueden copiar como borrador.
- `/c/<slug>/<uid>/`: cuestionario publicado de una empresa.
- `/w/<workspace_uid>/cuestionarios/`: lista de cuestionarios, cupo publicado
  de la empresa y acciones de publicación/despublicación.
- `/w/<workspace_uid>/cuestionarios/<uid>/editar/`: edición de borradores. La
  configuración se valida en el servidor con el motor de funnels y no se
  guarda si es inválida; los cuestionarios publicados muestran que deben
  despublicarse antes de editarse.
- `/w/<workspace_uid>/`: resumen del espacio.
- `/w/<workspace_uid>/suscripcion/portal/`: portal de facturación, solo para
  propietario y administrador.
- `/w/<workspace_uid>/contactos/` y
  `/w/<workspace_uid>/contact/<uid>/`: búsqueda, diagnóstico y seguimiento de
  contactos.
- `/w/<workspace_uid>/miembros/`: invitación y permisos para propietarios y
  administradores.
- `/w/<workspace_uid>/mi-evento/`: configuración y vista previa del popup de
  la empresa; propietarios y administradores pueden guardar borrador o enviar
  el evento a revisión.
- `/w/<workspace_uid>/integraciones/`: webhooks salientes para propietarios y
  administradores; configura destinos HTTPS, mapeos de segmento, secretos y
  consulta entregas.
- `/plataforma/`: consola de empresas para administradores de plataforma.
- `/e/<slug>/`: página de evento; registra el consentimiento y las respuestas
  en el workspace del evento.
- `/cron/limpiar-temporales/`: limpieza GET protegida por `CRON_SECRET`.
- `/cron/procesar-eventos-salida/`: procesamiento por lotes de webhooks,
  protegido por `CRON_SECRET`.

## Integración CRM y WhatsApp

Clear-IA emite webhooks firmados y guarda los eventos en una outbox; no llama a
un CRM real ni a APIs de WhatsApp. Merkatics debe implementar el receptor, la
creación/actualización en el CRM y la acción de WhatsApp Business según
`accion_sugerida`. Los eventos reales solo se crean después de un envío con
consentimiento, y nunca incluyen respuestas del cuestionario. La vista previa
y las demostraciones no generan eventos.

Consulta [`docs/integracion-crm-whatsapp.md`](docs/integracion-crm-whatsapp.md)
para el contrato JSON v1.0, verificación HMAC, idempotencia, reintentos y las
definiciones que faltan de Merkatics. El secreto de cada integración se muestra
una sola vez y se almacena cifrado con `INTEGRATIONS_ENCRYPTION_KEY`.

Para probar localmente, configura el secreto temporal del receptor y arráncalo:

```powershell
$env:CLEARIA_WEBHOOK_SECRET = "<secreto mostrado una sola vez>"
py scripts\receptor_demo.py
```

En `DEBUG=True`, configura una integración a `http://localhost:8765/`. En
producción se aceptan únicamente destinos HTTPS con direcciones IP públicas.
Al guardar la URL se resuelven y fijan las direcciones públicas aprobadas; las
entregas reutilizan esas IP para evitar DNS rebinding y no hacen una consulta
DNS en el flujo del prospecto.
El cron llama cada minuto a `/cron/procesar-eventos-salida/`; para
procesar un lote manualmente:

```powershell
py manage.py procesar_eventos_salida --limite 50
```

Las entregas tienen un timeout breve y una política de máximo cinco intentos
totales (inicial más cuatro reintentos). Los fallos no eliminan la outbox y se
pueden reintentar desde el panel. El contrato completo y la decisión
arquitectónica están en `docs/integracion-crm-whatsapp.md` y
`spec/decisiones-v1.md`.

Los paneles requieren una membresía activa y sus permisos correspondientes. Los
objetos de workspace se consultan con alcance explícito; los enlaces públicos
usan UUID y un workspace suspendido o un cuestionario no publicado responde
404.

Los eventos tienen un popup por empresa. La empresa activa lo edita y envía a
revisión; solo la plataforma puede aprobarlo, rechazarlo o despublicarlo. Los
eventos vigentes con cuestionario aún publicado aparecen en el carrusel de
inicio. La empresa suspendida deja su popup en borrador y no se republica al
reactivarla.

La eliminación de empresas está disponible solo para AdminPlataforma, requiere
POST con CSRF, escribir el slug exacto y que la empresa esté suspendida o no
tenga propietario activo. Los slugs protegidos se mantienen centralizados.
Stripe Sandbox cancela la suscripción antes del borrado; el resumen indica los
registros eliminados. La liberación de la prueba gratuita es opcional y viene
desmarcada. Las cuentas de usuario no se eliminan y un marcador evita recrear
la empresa por eventos Stripe atrasados.

Los límites provisionales de cuestionarios publicados se comparten entre todos
los miembros de cada empresa: Inicial permite 3, Pro 10, Avanzado 25 e Interno
no tiene límite. Un plan desconocido usa el límite Inicial. La interfaz marca
estos valores como provisionales y muestra `Precio de prueba: 1 USD`. La
publicación y despublicación bloquean la fila del workspace dentro de una
transacción para que dos publicaciones no consuman el mismo cupo.

El diagnóstico muestra la recomendación de template, el motivo devuelto por el
resultado base y la calculadora de impacto portada de Proy. La calculadora
conserva sus valores iniciales, fórmulas, gráfica acumulada de 12 meses y texto
ilustrativo. No presenta puntaje ni segmento.

Las nuevas suscripciones usan Stripe Checkout en modo Sandbox, con una prueba
de 7 días y precio de 1 USD/mes. Esta aplicación no solicita ni almacena datos
de tarjeta. Configura en Stripe un precio recurrente de prueba de 1 USD y un
webhook que apunte a `/suscripcion/webhook/`; sus eventos deben incluir
`checkout.session.completed`, `invoice.paid`, `invoice.payment_failed`,
`customer.subscription.updated` y `customer.subscription.deleted`. La CLI de
Stripe es opcional y no se usa en las pruebas automatizadas. Para recibir eventos
en un servidor local, puedes reenviarlos con:

```powershell
stripe listen --forward-to localhost:8000/suscripcion/webhook/
```

Configura en `.env` el `whsec_...` de prueba que informa el comando; no lo
publiques. Para el pago de prueba usa `4242 4242 4242 4242`.
El correo puede utilizar una sola prueba gratuita. Al cancelarse o quedar
impaga la suscripción, la empresa se suspende y sus datos se conservan.

## Pruebas y comprobaciones

Las pruebas usan SQLite en memoria y no escriben en la base MySQL de desarrollo:

```powershell
py manage.py test --settings=config.settings_test
py manage.py check --settings=config.settings_test
py manage.py makemigrations --check --settings=config.settings_test
```

La integración Stripe requiere la dependencia Python `stripe` declarada en
`requirements.txt`. Antes de desplegar, verifica también la base MySQL
configurada en `.env`:

```powershell
py manage.py check
py manage.py makemigrations --check
py manage.py migrate
py manage.py collectstatic --noinput
py manage.py generar_diccionario
py manage.py verificar_entorno
```

`docs/base-de-datos.md` se genera desde los modelos; enumera tablas, campos,
relaciones, claves, índices y un diagrama Mermaid. Consulta
[`docs/despliegue.md`](docs/despliegue.md) para el checklist portable y la
configuración de demostración en Vercel. El despliegue no se realiza desde este
repositorio automáticamente.
