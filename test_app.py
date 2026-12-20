import base64
import os
import re
import sqlite3
import tempfile
import unittest
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app import create_app
from zcash import format_taz, testnet_address


# Public testnet examples for offline tests only. Never fund these addresses.
ORGANIZER = "ztestsapling10yy2ex5dcqkclhc7z7yrnjq2z6feyjad56ptwlfgmy77dmaqqrl9gyhprdx59qgmsnyfska2kez"
ATTENDEE = "utest1jha9q2fwxjug08svdhza6jgmvvfdqyujqes80kj2gpmjsytcltjsslzpjj5gy8z2958yhdlqn4568jeu5d9fec6yme4rh3g4lqvvkjh8"
PAYMENT = "a1" * 32
REFUND = "b2" * 32


class RefundDeskTest(unittest.TestCase):
    def setUp(self):
        instance = Path(__file__).resolve().parent / "instance"
        instance.mkdir(exist_ok=True)
        descriptor, filename = tempfile.mkstemp(prefix="refund-desk-test-", suffix=".sqlite3", dir=instance)
        os.close(descriptor)
        self.database = database = Path(filename)
        self.addCleanup(database.unlink, missing_ok=True)
        self.app = app = create_app({
            "TESTING": True,
            "DATABASE": database,
            "RECEIVE_ADDRESS": ORGANIZER,
            "ORGANIZER_PASSWORD": "local-test-password",
        })
        self.attendee = app.test_client()
        self.organizer = app.test_client()
        login = self.organizer.get("/organizer/login")
        self.organizer.post("/organizer/login", data={"csrf": self.csrf(login), "password": "local-test-password"})

    def csrf(self, response):
        return re.search(rb'name="csrf" value="([^"]+)"', response.data)[1].decode()

    def book(self):
        home = self.attendee.get("/")
        response = self.attendee.post("/book", data={"csrf": self.csrf(home), "refund_address": ATTENDEE})
        self.assertEqual(response.status_code, 302)
        receipt = self.attendee.get(response.location)
        reference = re.search(rb'<span class="mono">([0-9A-F]+)</span>', receipt.data)[1].decode()
        return response.location, reference

    def record(self, ticket, kind, txid, *, checked=True):
        dashboard = self.organizer.get("/organizer")
        return self.organizer.post(f"/organizer/ticket/{ticket}/{kind}", data={
            "csrf": self.csrf(dashboard), "txid": txid, "wallet_checked": "yes" if checked else "",
        }, follow_redirects=True)

    def cancel(self):
        dashboard = self.organizer.get("/organizer")
        return self.organizer.post("/organizer/cancel", data={"csrf": self.csrf(dashboard)}, follow_redirects=True)

    def assert_request(self, response, address, memo):
        uri = unescape(re.search(rb'href="(zcash:[^"]+)"', response.data)[1].decode())
        request = urlsplit(uri)
        query = parse_qs(request.query)
        self.assertEqual(request.scheme, "zcash")
        self.assertEqual(request.path, address)
        self.assertEqual(set(query), {"amount", "memo"})
        self.assertRegex(query["memo"][0], r"^[a-zA-Z0-9_-]+$")
        self.assertEqual(query["amount"], ["0.01"])
        self.assertEqual(base64.urlsafe_b64decode(query["memo"][0] + "==").decode(), memo)

    def test_network_checksum_and_organizer_address(self):
        self.assertEqual(testnet_address(ATTENDEE.upper()), ATTENDEE)
        self.assertEqual(testnet_address(ORGANIZER), ORGANIZER)
        for address in (ATTENDEE[:-1] + "q", ORGANIZER[:-1] + "q", "u1" + ATTENDEE[6:],
                        "tmEZhbWHTpdKMw5it8YDspUXSMGQyFwovpU", "U" + ATTENDEE[1:],
                        "utest1" + "q" * 120, ORGANIZER.upper(), "", ATTENDEE + "?amount=1"):
            with self.subTest(address=address):
                response = self.attendee.post("/book", data={
                    "csrf": self.csrf(self.attendee.get("/")), "refund_address": address,
                }, follow_redirects=True)
                self.assertIn(b"Check the address and checksum", response.data)
        self.assertIn(b"No tickets yet", self.organizer.get("/organizer").data)

    def test_exact_zatoshis(self):
        for value, expected in [(1, "0.00000001"), (100_000_000, "1"), (123_456_789, "1.23456789")]:
            self.assertEqual(format_taz(value), expected)

    def test_receipt_is_scoped_and_never_stored_as_a_bearer_link(self):
        url, ticket = self.book()
        other_url, other = self.book()
        token = url.rsplit("/", 1)[1]
        with sqlite3.connect(self.database) as db:
            digest = db.execute("SELECT receipt FROM tickets WHERE reference = ?", (ticket,)).fetchone()[0]
        db.close()
        self.assertEqual(len(digest), 64)
        self.assertNotIn(token, digest)
        self.assertEqual(self.attendee.get("/receipt/" + digest).status_code, 404)
        self.assertEqual(self.attendee.get("/receipt/" + ticket).status_code, 404)
        self.assertNotIn(other.encode(), self.attendee.get(url).data)
        self.assertNotIn(token.encode(), self.organizer.get("/organizer").data)
        self.assertNotIn(ticket.encode(), self.attendee.get(other_url).data)
        self.assertEqual(self.attendee.get("/", headers={"Host": "example.org"}).status_code, 400)
        for route in (url, url + "/qr", "/organizer"):
            response = self.organizer.get(route)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])

    def test_legacy_receipt_survives_restart(self):
        url, ticket = self.book()
        token = url.rsplit("/", 1)[1]
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE tickets SET receipt=? WHERE reference=?", (token, ticket))
        db.close()
        for _ in range(2):
            restarted = create_app({"DATABASE": self.database, "TESTING": True})
            self.assertIn(ticket.encode(), restarted.test_client().get(url).data)

    def test_logout_blocks_refund_qr_and_stale_forms(self):
        _, ticket = self.book()
        self.record(ticket, "payment", PAYMENT)
        dashboard = self.cancel()
        qr = f"/organizer/refund/{ticket}/qr"
        self.assertEqual(self.organizer.get(qr).mimetype, "image/svg+xml")
        self.assertEqual(self.attendee.get(qr).location, "/organizer/login")
        csrf = self.csrf(dashboard)
        self.organizer.post("/organizer/logout", data={"csrf": csrf})
        self.assertEqual(self.organizer.get(qr).location, "/organizer/login")
        stale = self.organizer.post(f"/organizer/ticket/{ticket}/refund", data={
            "csrf": csrf, "txid": REFUND, "wallet_checked": "yes",
        })
        self.assertEqual(stale.status_code, 400)

    def test_ticket_payment_cancellation_and_refund(self):
        receipt_url, ticket = self.book()
        receipt = self.attendee.get(receipt_url)
        self.assert_request(receipt, ORGANIZER, f"Ticket {ticket}")
        qr = self.attendee.get(receipt_url + "/qr")
        self.assertEqual(qr.mimetype, "image/svg+xml")
        self.assertIn(b"<svg", qr.data)

        premature = self.record(ticket, "refund", REFUND)
        self.assertIn(b"requires a recorded payment and a canceled event", premature.data)
        self.record(ticket, "payment", PAYMENT)
        self.assertIn(b"Your ticket is paid", self.attendee.get(receipt_url).data)

        canceled = self.cancel()
        self.assert_request(canceled, ATTENDEE, f"Refund {ticket}")
        self.assertIn(b"Refund due", self.attendee.get(receipt_url).data)
        self.assertEqual(self.attendee.get(receipt_url + "/qr").status_code, 404)

        self.record(ticket, "refund", REFUND)
        receipt = self.attendee.get(receipt_url)
        self.assertIn(b"Refund recorded", receipt.data)
        self.assertIn(REFUND.encode(), receipt.data)
        self.assertNotIn(ATTENDEE.encode(), receipt.data)
        self.assertEqual(self.organizer.get(f"/organizer/refund/{ticket}/qr").status_code, 404)

    def test_unauthorized_transfer_and_cancel_are_blocked(self):
        _, ticket = self.book()
        token = self.csrf(self.attendee.get("/"))
        self.assertEqual(self.attendee.post("/organizer/cancel", data={"csrf": token}).location, "/organizer/login")
        rejected = self.attendee.post(f"/organizer/ticket/{ticket}/payment", data={"csrf": token, "txid": PAYMENT})
        self.assertEqual(rejected.location, "/organizer/login")
        self.assertEqual(self.organizer.post("/organizer/cancel").status_code, 400)
        self.assertIn(b"Bookings open", self.organizer.get("/organizer").data)

    def test_transfer_id_cannot_be_reused(self):
        _, first = self.book()
        second_url, second = self.book()
        unchecked = self.record(first, "payment", PAYMENT, checked=False)
        self.assertIn(b"Confirm the transfer details", unchecked.data)
        self.record(first, "payment", PAYMENT)
        duplicate = self.record(second, "payment", PAYMENT)
        self.assertIn(b"already been recorded", duplicate.data)
        self.assertIn(b"Awaiting payment", self.attendee.get(second_url).data)
        self.cancel()
        same_transfer = self.record(first, "refund", PAYMENT)
        self.assertIn(b"already been recorded", same_transfer.data)

    def test_cancellation_closes_booking_and_allows_late_payment_to_be_refunded(self):
        receipt_url, ticket = self.book()
        open_form = self.attendee.get("/")
        self.cancel()
        self.assertIn(b"This ticket is closed", self.attendee.get(receipt_url).data)
        closed = self.attendee.post("/book", data={"csrf": self.csrf(open_form), "refund_address": ATTENDEE})
        self.assertEqual(closed.location, "/")
        self.record(ticket, "payment", PAYMENT)
        self.assertIn(b"Refund due", self.attendee.get(receipt_url).data)


if __name__ == "__main__":
    unittest.main()
