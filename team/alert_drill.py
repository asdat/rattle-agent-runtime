"""One synthetic notification to an explicitly configured sandbox. Preview by default."""

import argparse
import json
import os
import secrets

from team_ops import notify


def run(channel, send=False):
    if channel not in ("slack", "telegram"):
        raise ValueError("Unsupported channel")
    reference = secrets.token_hex(6)
    message = (
        f"Rattle test {reference} | Synthetic unknown outcome for ticket 2. "
        "No real incident. Please confirm this reference to the drill owner."
    )
    if not send:
        return {"mode": "preview", "channel": channel, "message": message}
    names = (
        ("SLACK_WEBHOOK_URL",)
        if channel == "slack"
        else ("TELEGRAM_CHAT_ID", "TELEGRAM_BOT_TOKEN")
    )
    credentials = {name: os.environ.get("RATTLE_SANDBOX_" + name) for name in names}
    if not all(credentials.values()):
        raise ValueError("Missing sandbox configuration. Nothing sent.")
    notify(channel, message, credentials=credentials)
    return {
        "mode": "provider_accepted",
        "reference": reference,
        "channel": channel,
        "human_confirmed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=["slack", "telegram"])
    parser.add_argument("--send-to-sandbox", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.channel, args.send_to_sandbox)
    except Exception:
        raise SystemExit(
            "Delivery unconfirmed. Verify sandbox settings and check the destination before retrying."
        ) from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
