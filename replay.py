"""Offline walkthrough of the two sanitized Zingo receipts. No wallet connectivity."""

import json
import logging
import os
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path

from app import PRICE_ZAT, TXID, create_app

# Public test vectors stand in for the undisclosed addresses. Never send to these.
ORGANIZER = "ztestsapling10yy2ex5dcqkclhc7z7yrnjq2z6feyjad56ptwlfgmy77dmaqqrl9gyhprdx59qgmsnyfska2kez"
ATTENDEE = "utest1jha9q2fwxjug08svdhza6jgmvvfdqyujqes80kj2gpmjsytcltjsslzpjj5gy8z2958yhdlqn4568jeu5d9fec6yme4rh3g4lqvvkjh8"
EVIDENCE = Path(__file__).parent / "evidence" / "testnet-round-trip.json"


def check_records(data):
    """Check consistency with one ticket. This cannot establish chain inclusion."""
    reference = data["ticket_reference"]
    payment, refund = data["transfers"]
    if data["network"] != "Zcash public testnet" or payment["txid"] == refund["txid"]:
        raise ValueError("Expected two different public testnet transactions")
    for row, wallet, label in [(payment, "organizer", "Ticket"), (refund, "attendee", "Refund")]:
        if not (
            row["receiving_wallet"] == wallet and row["status"] == "confirmed"
            and row["memo"] == f"{label} {reference}" and row["received_zatoshis"] == PRICE_ZAT
            and TXID.fullmatch(row["txid"]) and row["txid"] != "0" * 64
            and 0 < payment["block_height"] < refund["block_height"]
        ):
            raise ValueError(f"Unexpected {label} confirmation")
    return {"reference": reference, "payment": payment, "refund": refund, "attendee": ATTENDEE}


@contextmanager
def replay_app():
    folder = Path(__file__).parent / "instance"
    folder.mkdir(exist_ok=True)
    fd, name = tempfile.mkstemp(dir=folder, prefix="replay-", suffix=".sqlite3")
    os.close(fd)
    try:
        yield create_app({
            "DATABASE": name,
            "ORGANIZER_PASSWORD": "replay",
            "RECEIVE_ADDRESS": ORGANIZER,
            "SECRET_KEY": secrets.token_hex(32),
            "SESSION_COOKIE_NAME": "zecreturn_replay",
            "REPLAY": check_records(json.loads(EVIDENCE.read_text(encoding="utf-8"))),
        })
    finally:
        Path(name).unlink(missing_ok=True)


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = int(os.environ.get("REFUND_DESK_PORT", "8001"))
    with replay_app() as app:
        print(f"Offline replay at http://127.0.0.1:{port}/ - no wallet needed")
        app.run(host="127.0.0.1", port=port, debug=False)
