"""Act as Meta: send a signed test message to the local server.

    python -m scripts.simulate_webhook "When does the hostel close?"
    python -m scripts.simulate_webhook "Hi" --repeat 3     # duplicate deliveries
    python -m scripts.simulate_webhook "Hi" --bad-signature

The sender is a made-up number, so this needs WHATSAPP_SENDER=mock.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from uuid import uuid4

from app.core.config import Settings
from app.whatsapp.signature import sign


def build_body(text: str) -> bytes:
    message = {
        "from": "15550001111",
        "from_user_id": "US.00000000000000000001",
        "id": f"wamid.simulated-{uuid4().hex}",
        "timestamp": str(int(time.time())),
        "type": "text",
        "text": {"body": text},
    }
    value = {"messaging_product": "whatsapp", "messages": [message]}
    entry = {"id": "0", "changes": [{"field": "messages", "value": value}]}
    return json.dumps({"object": "whatsapp_business_account", "entry": [entry]}).encode()


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a fake WhatsApp message to the local server.")
    parser.add_argument("text")
    parser.add_argument("--repeat", type=int, default=1, help="deliver the same message N times")
    parser.add_argument("--bad-signature", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8000/webhooks/whatsapp")
    args = parser.parse_args()

    settings = Settings()
    if settings.whatsapp_sender != "mock":
        print("Set WHATSAPP_SENDER=mock in .env and restart the server first: with the real\n"
              "sender, it would try to message the made-up number.", file=sys.stderr)
        return 1
    secret = settings.whatsapp_app_secret
    if secret is None:
        print("WHATSAPP_APP_SECRET is not set in .env", file=sys.stderr)
        return 1
    body = build_body(args.text)
    signature = sign(body, "wrong" if args.bad_signature else secret.get_secret_value())
    for _ in range(args.repeat):
        request = urllib.request.Request(
            args.url,
            data=body,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                print(response.status, response.read().decode())
        except urllib.error.HTTPError as error:
            print(error.code, error.read().decode())
        except urllib.error.URLError as error:
            print(f"Cannot reach the server: {error.reason}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
