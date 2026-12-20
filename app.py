import hashlib
import io
import os
import re
import secrets
import sqlite3
from pathlib import Path

import qrcode
from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from qrcode.image.svg import SvgPathImage

from zcash import format_taz, payment_request, testnet_address


EVENT_NAME = "Campus Repair Workshop"
PRICE_ZAT = 1_000_000
TXID = re.compile(r"[0-9a-f]{64}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS event (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    cancelled_at TEXT
);
INSERT OR IGNORE INTO event (id) VALUES (1);

CREATE TABLE IF NOT EXISTS tickets (
    reference TEXT PRIMARY KEY,
    receipt TEXT NOT NULL UNIQUE,
    payment_address TEXT NOT NULL,
    refund_address TEXT NOT NULL,
    price_zat INTEGER NOT NULL CHECK (price_zat > 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transfers (
    txid TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(reference),
    kind TEXT NOT NULL CHECK (kind IN ('payment', 'refund')),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (ticket, kind)
);
"""

TICKET_QUERY = """
SELECT tickets.*, payment.txid AS payment_txid, refund.txid AS refund_txid
FROM tickets
LEFT JOIN transfers AS payment ON payment.ticket = tickets.reference AND payment.kind = 'payment'
LEFT JOIN transfers AS refund ON refund.ticket = tickets.reference AND refund.kind = 'refund'
"""


def receipt_digest(token):
    # A random 192-bit bearer token belongs in the attendee's URL only.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(g.database)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def event_cancelled(db):
    return db.execute("SELECT cancelled_at FROM event WHERE id = 1").fetchone()["cancelled_at"] is not None


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("REFUND_DESK_SECRET") or secrets.token_hex(32),
        DATABASE=os.environ.get("REFUND_DESK_DB") or str(Path(app.instance_path) / "refund-desk.sqlite3"),
        RECEIVE_ADDRESS=os.environ.get("REFUND_DESK_RECEIVE_ADDRESS", ""),
        ORGANIZER_PASSWORD=os.environ.get("REFUND_DESK_ORGANIZER_PASSWORD", ""),
        SESSION_COOKIE_SAMESITE="Strict",
        TRUSTED_HOSTS=["127.0.0.1", "localhost"],
        MAX_CONTENT_LENGTH=16_384,
    )
    if config:
        app.config.update(config)

    replay = app.config.get("REPLAY")
    receive_address = testnet_address(app.config["RECEIVE_ADDRESS"])
    password = app.config["ORGANIZER_PASSWORD"].encode("utf-8")
    ready = bool(receive_address and password)
    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as db:
        db.executescript(SCHEMA)
        # Upgrade existing 32-character links without invalidating bookmarks.
        db.execute("BEGIN IMMEDIATE")
        legacy = db.execute("SELECT receipt FROM tickets WHERE length(receipt) = 32").fetchall()
        for (token,) in legacy:
            db.execute("UPDATE tickets SET receipt = ? WHERE receipt = ?", (receipt_digest(token), token))
    db.close()

    @app.before_request
    def request_setup():
        g.database = database
        if replay and request.endpoint in {"payment_qr", "refund_qr"}:
            abort(404)
        if request.method == "POST":
            expected = session.get("csrf", "").encode("utf-8")
            supplied = request.form.get("csrf", "").encode("utf-8")
            if not expected or not secrets.compare_digest(expected, supplied):
                abort(400, "This form expired. Reload the page and try again.")
        if request.path.startswith("/organizer") and request.endpoint != "login":
            if not session.get("organizer"):
                return redirect(url_for("login"))

    @app.teardown_appcontext
    def close_connection(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.after_request
    def privacy_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'; object-src 'none'"
        )
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.context_processor
    def template_values():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return {"replay": replay, "csrf": session["csrf"], "event_name": EVENT_NAME, "format_taz": format_taz}

    @app.get("/")
    def booking():
        return render_template("booking.html", ready=ready, cancelled=event_cancelled(get_db()), price=format_taz(PRICE_ZAT))

    @app.post("/book")
    def book():
        if not ready:
            abort(503, "Configure the organizer wallet and password before booking.")
        refund_address = replay["attendee"] if replay else testnet_address(request.form.get("refund_address", ""))
        if not refund_address or refund_address == receive_address:
            flash("Check the address and checksum. Use a different shielded testnet address from the attendee wallet.", "error")
            return redirect(url_for("booking"))

        db = get_db()
        reference = replay["reference"] if replay else secrets.token_hex(5).upper()
        receipt = secrets.token_urlsafe(24)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if event_cancelled(db):
                flash("Bookings are closed for this event.", "error")
                return redirect(url_for("booking"))
            if replay and db.execute("SELECT 1 FROM tickets").fetchone():
                flash("Replay already started. Use the original receipt or restart replay.py.", "error")
                return redirect(url_for("organizer"))
            db.execute(
                "INSERT INTO tickets (reference, receipt, payment_address, refund_address, price_zat) VALUES (?, ?, ?, ?, ?)",
                (reference, receipt_digest(receipt), receive_address, refund_address, PRICE_ZAT),
            )
        return redirect(url_for("receipt_page", token=receipt))

    @app.get("/receipt/<token>")
    def receipt_page(token):
        db = get_db()
        ticket = db.execute(TICKET_QUERY + " WHERE tickets.receipt = ?", (receipt_digest(token),)).fetchone()
        if ticket is None:
            abort(404)
        cancelled = event_cancelled(db)
        instruction = None
        if not cancelled and not ticket["payment_txid"]:
            instruction = payment_request(ticket, "payment")
        return render_template("receipt.html", ticket=ticket, token=token, cancelled=cancelled, instruction=instruction)

    @app.get("/receipt/<token>/qr")
    def payment_qr(token):
        db = get_db()
        ticket = db.execute(TICKET_QUERY + " WHERE tickets.receipt = ?", (receipt_digest(token),)).fetchone()
        if ticket is None or ticket["payment_txid"] or event_cancelled(db):
            abort(404)
        return qr_response(payment_request(ticket, "payment")["uri"])

    @app.route("/organizer/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            supplied = request.form.get("password", "").encode("utf-8")
            if password and secrets.compare_digest(password, supplied):
                session.clear()
                session["organizer"] = True
                return redirect(url_for("organizer"))
            flash("Check the organizer password and try again.", "error")
        return render_template("login.html", configured=bool(password))

    @app.post("/organizer/logout")
    def logout():
        session.clear()
        return redirect(url_for("booking"))

    @app.get("/organizer")
    def organizer():
        db = get_db()
        cancelled = event_cancelled(db)
        tickets = db.execute(TICKET_QUERY + " ORDER BY tickets.created_at DESC, tickets.reference").fetchall()
        refund_requests = {
            ticket["reference"]: payment_request(ticket, "refund")
            for ticket in tickets
            if cancelled and ticket["payment_txid"] and not ticket["refund_txid"]
        }
        return render_template(
            "organizer.html", tickets=tickets, cancelled=cancelled, refund_requests=refund_requests,
            due_zat=sum(ticket["price_zat"] for ticket in tickets if ticket["reference"] in refund_requests),
        )

    @app.post("/organizer/cancel")
    def cancel_event():
        db = get_db()
        with db:
            db.execute("UPDATE event SET cancelled_at = CURRENT_TIMESTAMP WHERE id = 1 AND cancelled_at IS NULL")
        return redirect(url_for("organizer"))

    @app.get("/organizer/refund/<reference>/qr")
    def refund_qr(reference):
        db = get_db()
        ticket = db.execute(TICKET_QUERY + " WHERE tickets.reference = ?", (reference,)).fetchone()
        if ticket is None or not event_cancelled(db) or not ticket["payment_txid"] or ticket["refund_txid"]:
            abort(404)
        return qr_response(payment_request(ticket, "refund")["uri"])

    @app.post("/organizer/ticket/<reference>/<kind>")
    def record_transfer(reference, kind):
        if kind not in {"payment", "refund"}:
            abort(404)
        txid = request.form.get("txid", "").strip().lower()
        if not TXID.fullmatch(txid) or txid == "0" * 64:
            flash("Enter the 64-character transaction ID from the wallet.", "error")
            return redirect(url_for("organizer"))
        if replay and txid != replay[kind]["txid"]:
            flash("That ID does not match the archived wallet record.", "error")
            return redirect(url_for("organizer"))
        if request.form.get("wallet_checked") != "yes":
            flash("Confirm the transfer details in the wallet before recording it.", "error")
            return redirect(url_for("organizer"))

        db = get_db()
        with db:
            db.execute("BEGIN IMMEDIATE")
            ticket = db.execute(TICKET_QUERY + " WHERE tickets.reference = ?", (reference,)).fetchone()
            if ticket is None:
                abort(404)
            if ticket[f"{kind}_txid"] == txid:
                return redirect(url_for("organizer"))
            if kind == "refund" and (not event_cancelled(db) or not ticket["payment_txid"]):
                flash("A refund requires a recorded payment and a canceled event.", "error")
                return redirect(url_for("organizer"))
            try:
                db.execute("INSERT INTO transfers (txid, ticket, kind) VALUES (?, ?, ?)", (txid, reference, kind))
            except sqlite3.IntegrityError:
                flash("This wallet transaction or ticket action has already been recorded.", "error")
                return redirect(url_for("organizer"))
        flash(f"{kind.capitalize()} recorded for ticket {reference}.", "success")
        return redirect(url_for("organizer"))

    return app


def qr_response(uri):
    image = qrcode.make(uri, image_factory=SvgPathImage, box_size=6, border=4)
    buffer = io.BytesIO()
    image.save(buffer)
    buffer.seek(0)
    return send_file(buffer, mimetype="image/svg+xml")


if __name__ == "__main__":
    # Receipt URLs contain private access tokens. Suppress the dev server's request log.
    import logging

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    create_app().run(debug=False, host="127.0.0.1", port=int(os.environ.get("REFUND_DESK_PORT", "8000")))
