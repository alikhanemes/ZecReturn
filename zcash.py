"""Testnet address screening and single-recipient ZIP 321 requests."""

import base64
from urllib.parse import urlencode

ALPHABET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
GENERATORS = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)


def _checksum(prefix, words):
    # BIP 173 / BIP 350. ZIP 316 allows Unified Addresses longer than 90 chars.
    expanded = [ord(c) >> 5 for c in prefix] + [0] + [ord(c) & 31 for c in prefix]
    check = 1
    for word in expanded + words:
        high = check >> 25
        check = ((check & 0x1FFFFFF) << 5) ^ word
        for bit, generator in enumerate(GENERATORS):
            if high & (1 << bit):
                check ^= generator
    return check


def testnet_address(value):
    """Check network, casing, byte padding and checksum. Wallets validate receivers."""
    value = value.strip()
    if not value.isascii() or len(value) > 500 or not (value.islower() or value.isupper()):
        return None
    address = value.lower()
    prefix, _, data = address.partition("1")
    if prefix not in {"utest", "zutest", "ztestsapling"} or len(data) < 75:
        return None
    words = [ALPHABET.find(c) for c in data]
    if -1 in words:
        return None
    size, padding = divmod((len(words) - 6) * 5, 8)
    if padding > 4 or words[-7] & ((1 << padding) - 1):
        return None
    sapling = prefix == "ztestsapling"
    if (sapling and size != 43) or (not sapling and size < 48):
        return None
    expected = 1 if sapling else 0x2BC830A3
    return address if _checksum(prefix, words) == expected else None


def format_taz(zatoshis):
    whole, fraction = divmod(zatoshis, 100_000_000)
    return f"{whole}.{fraction:08d}".rstrip("0").rstrip(".")


def payment_request(ticket, kind):
    label = {"payment": "Ticket", "refund": "Refund"}[kind]
    address = ticket[f"{kind}_address"]
    memo = f"{label} {ticket['reference']}"
    amount = format_taz(ticket["price_zat"])
    encoded_memo = base64.urlsafe_b64encode(memo.encode("utf-8")).decode("ascii").rstrip("=")
    uri = f"zcash:{address}?{urlencode({'amount': amount, 'memo': encoded_memo})}"
    return {"address": address, "amount": amount, "memo": memo, "uri": uri}
