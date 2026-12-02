import argparse
import hashlib
import hmac
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer


MAX_BODY_BYTES = 65_536
MAX_TIMESTAMP_AGE_SECONDS = 300


class WebhookHandler(BaseHTTPRequestHandler):
    server_version = "ClearIAWebhookDemo/1.0"

    def do_POST(self):
        if self.path != "/":
            self.send_error(404)
            return
        if self.headers.get("Transfer-Encoding"):
            self.send_error(411, "Content-Length requerido")
            return
        try:
            content_length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.send_error(411, "Content-Length inválido")
            return
        if not 0 < content_length <= MAX_BODY_BYTES:
            self.send_error(413, "Cuerpo fuera del límite permitido")
            return

        raw_body = self.rfile.read(content_length)
        if len(raw_body) != content_length:
            self.send_error(400, "Cuerpo incompleto")
            return
        secret = self.server.webhook_secret
        timestamp = self.headers.get("X-ClearIA-Timestamp", "")
        received_signature = self.headers.get("X-ClearIA-Signature", "")
        delivery_id = self.headers.get("X-ClearIA-Delivery", "")
        event_type = self.headers.get("X-ClearIA-Event", "")
        try:
            timestamp_value = int(timestamp)
        except ValueError:
            self.send_error(401, "Timestamp inválido")
            return
        if abs(int(time.time()) - timestamp_value) > MAX_TIMESTAMP_AGE_SECONDS:
            self.send_error(401, "Timestamp vencido")
            return

        digest = hmac.new(
            secret.encode("utf-8"),
            timestamp.encode("ascii") + b"." + raw_body,
            hashlib.sha256,
        ).hexdigest()
        expected_signature = f"v1={digest}"
        if not hmac.compare_digest(expected_signature, received_signature):
            self.send_error(401, "Firma inválida")
            return

        try:
            payload = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_error(400, "JSON inválido")
            return
        if (
            not isinstance(payload, dict)
            or payload.get("id_evento") != delivery_id
            or payload.get("tipo") != event_type
        ):
            self.send_error(400, "Cabeceras y cuerpo no coinciden")
            return

        print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
        self.send_response(204)
        self.end_headers()

    def log_message(self, format_string, *args):
        sys.stderr.write(
            "%s - %s\n"
            % (self.address_string(), format_string % args)
        )


def main():
    parser = argparse.ArgumentParser(
        description="Receptor local de demostración de webhooks Clear-IA."
    )
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--puerto", type=int, default=8765)
    args = parser.parse_args()
    secret = os.environ.get("CLEARIA_WEBHOOK_SECRET", "")
    if not secret:
        parser.error("Configura CLEARIA_WEBHOOK_SECRET en el entorno.")

    server = HTTPServer((args.host, args.puerto), WebhookHandler)
    server.webhook_secret = secret
    print(
        f"Receptor de demostración escuchando en http://{args.host}:{args.puerto}/",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nReceptor detenido.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
