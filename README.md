# ZecReturn

**Refund canceled event tickets with shielded Zcash.** A ticket costs 0.01 TAZ on public testnet. The organizer can see who is owed a refund by ticket number, and each attendee can check the result without an account.

[Zcash Build Weekend](https://buildz.cash/) · **Category I — Payments, Finance & Commerce** · [MIT](LICENSE)

**Try it without a wallet.** After [installation](#4-installation), run `python replay.py` and open [the offline walkthrough](http://127.0.0.1:8001/). It uses the [two archived Zingo confirmations](evidence/testnet-round-trip.json). For new payment links and QR codes, use [live testnet mode](#live-testnet).

## 1. Team

| Name | Role |
| --- | --- |
| Alikhan Zarubay | Project lead |
| Arystan Kudaibergenov | Product design and demo |

## 2. Project Description

A campus repair workshop gets canceled. Two students paid exactly the same amount. A third booked but never paid. A shielded payment does not give the organizer a reliable return address. Asking students to publish wallet screenshots or addresses in a group chat would expose their payment details.

ZecReturn asks for a fresh shielded return address **before checkout**. A unique memo distinguishes the two payments. Cancellation freezes checkout and turns the two paid tickets into a **0.02 TAZ** refund queue. Recording one refund leaves **0.01 TAZ** due. The unpaid ticket stays closed unless a payment arrives late, in which case the organizer can still match it and return it. Each student sees just their own receipt.

## 3. Zcash Integration

| Step | ZecReturn | Wallet |
| --- | --- | --- |
| Book | Screen the testnet return address. Create a private receipt, a [ZIP 321](https://zips.z.cash/zip-0321) payment link and a locally generated QR. | Attendee checks the organizer address, 0.01 TAZ and `Ticket <reference>`, then signs. |
| Reconcile | Record one unique payment transaction ID per ticket. | Organizer checks the confirmed receipt, amount and decrypted memo. |
| Cancel and refund | Generate a new request to the saved return address for the full original price with `Refund <reference>`. | Organizer checks outgoing history, pays the fee separately and signs. Attendee checks the incoming refund. |

Amounts use integer zatoshis. The memo is UTF-8 encoded as unpadded base64url in the request. The wallet provides shielding when it makes a shielded transfer. **Anyone who sees a URI or QR can read its contents.** ZecReturn never requests a seed, viewing key or spending key, and never signs or broadcasts a transaction.

### What the team observed on public testnet

Two separate Zingo wallets recorded these Ironwood transfers on December 19, 2026. Each recipient received 1,000,000 zatoshis. Each transaction had a separate 2,000-zatoshi fee.

| Receiving wallet | Memo | Block | Transaction ID |
| --- | --- | ---: | --- |
| Organizer | `Ticket 465E01079B` | 4,762,719 | `a291650ae574a9ab627557245e6626d87f1de52b5f11ac9581994cd30e1032d6` |
| Attendee | `Refund 465E01079B` | 4,762,725 | `d2dd1cd8f7d7afd29c44085559f3cacb69e69bdd7b6b46d9984c22ca34ceeec3` |

The [sanitized recipient records](evidence/testnet-round-trip.json) deliberately disclose this test ticket's two IDs, amounts, memos and block heights. A public transaction lookup alone cannot verify shielded amounts or memos. The replay checks the records for consistency. To independently reproduce the transfers, use your own wallets below.

### Who can see what

- **Public chain observers** can see transaction IDs, inclusion times and fees. For fully shielded transfers the addresses, transferred amount and memo stay private on chain. Timing can still correlate activity.
- **Organizer and local machine operator** can associate the ticket with its return address and both transaction IDs. SQLite stores those fields in plaintext. Keep the database, backups and wallet histories private.
- **Anyone with a receipt URL** can read that ticket's status and recorded IDs, plus its payment request while unpaid and open. The receipt omits the refund address. Only a SHA-256 digest of the random 192-bit URL token is stored for lookup. Browser history, screenshots and copied links can still expose the URL.
- **Browser protections** include session-bound CSRF checks, organizer sign-in, no-store and no-referrer headers, a same-origin content policy and no third-party scripts. The included launchers suppress routine request logging. No analytics or external QR service is used.

## 4. Installation

Use Python 3.10+ with pip and SQLite. Run these commands from the repository root. Flask and qrcode are the only direct third-party dependencies.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe replay.py
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python replay.py
```

In the commands below, use the same virtual environment's Python executable. Stop a server with Ctrl+C. Override the default port with `REFUND_DESK_PORT` if needed.

## 5. Running the Project

### Offline walkthrough

1. Open [127.0.0.1:8001](http://127.0.0.1:8001/) and select **Create ticket**. Leave the receipt open and follow its organizer link to a second tab.
2. Use the demo sign-in shown on the page. Match the archived amount and memo, check the box, then select **Record payment**. Refresh the receipt to see **Payment recorded**.
3. Choose **Cancel event** → **Confirm cancellation**. Expect **1 due** and **0.01 TAZ to return**. The booking page is now closed.
4. Expand **Prepare refund**. Compare the new memo to the attendee's archived record, check the box and select **Record refund**. Expect **0 due**. Refresh the original receipt to see **Refund recorded** and both IDs.

Restart `replay.py` to reset. The replay uses a fresh temporary database, substitute addresses and a separate browser session cookie. It accepts only the archived IDs. It has no wallet links or QR endpoints enabled and makes no network requests to Zcash.

### Live testnet

Use two separate, synced [Zingo testnet wallets](https://github.com/zingolabs/zingo-pc/releases). Fund the attendee with [testnet coins](https://faucet.testnet.valargroup.dev/) and give the organizer a separate fee reserve. Use fresh shielded testnet addresses. Never use mainnet funds. The original Refund Desk environment variable names remain supported.

**PowerShell**

```powershell
$env:REFUND_DESK_RECEIVE_ADDRESS = Read-Host 'Organizer testnet address'
$env:REFUND_DESK_ORGANIZER_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Local organizer password' -AsSecureString)).Password
.\.venv\Scripts\python.exe app.py
```

**Bash**

```bash
read -rp 'Organizer testnet address: ' REFUND_DESK_RECEIVE_ADDRESS
read -rsp 'Local organizer password: ' REFUND_DESK_ORGANIZER_PASSWORD
export REFUND_DESK_RECEIVE_ADDRESS REFUND_DESK_ORGANIZER_PASSWORD
.venv/bin/python app.py
```

Open [127.0.0.1:8000](http://127.0.0.1:8000/). The live database defaults to `instance/refund-desk.sqlite3`. Set `REFUND_DESK_DB` to a fresh file for another workshop. The default session signing secret rotates at restart. Use a unique password, keep the service on loopback and close the shell after the demo.

## 6. Testing

Run `python -m unittest -v` using the virtual environment. Expect **12 tests** and **OK**, with no wallet, keys or funds required.

| Check | Expected result |
| --- | --- |
| Incorrect checksum, wrong network or organizer's own address | No ticket is created. |
| Edited archived amount, memo, recipient, status or block order | Replay rejects the inconsistent record. |
| Missing CSRF token, unauthorized organizer action or signed-out QR access | Form rejected or sign-in required. |
| Repeated submission, reused ID or premature refund | No duplicate record or premature refund request. |
| Two paid, one unpaid and a retry | Balance goes from 0.02 to 0.01 to 0 TAZ. Unpaid ticket stays closed. |
| Payment arrives after cancellation | Existing ticket can enter the queue. New bookings remain blocked. |

**Live acceptance test.** Create a ticket using the attendee address and save its private link. Open the payment request or scan the QR. If the wallet lacks URI support, copy the address, amount and memo manually. Verify a shielded destination, sign and wait for confirmation. In a second browser session, sign in as organizer and match the incoming amount and memo before recording the transaction ID. Cancel the event and expand **Prepare refund**. Check for a prior send with this memo, verify the saved destination and sign the full 0.01 TAZ refund. After confirmation, record its ID. Refresh the receipt, match the two IDs and check the attendee wallet for the incoming 0.01 TAZ. The completed ticket should have no refund action left.

## 7. Project Limitations

- One event, one trusted organizer, exact payments and full refunds only. No automatic chain monitoring, escrow or guarantee of repayment. A recorded ID is an organizer assertion. The live app cannot detect a fabricated ID, incorrect wallet check, reorganization or duplicate send outside the app.
- Address checks cover testnet prefixes, case, length, padding and Bech32/Bech32m checksums. Wallets must validate the actual receivers and shielded destination. Address ownership is unverified. A saved payment URI can still be used after cancellation.
- The development server is for local use. It lacks production TLS, login rate limiting, receipt recovery, database encryption and automated retention controls. Losing a receipt link prevents self-service lookup. Use a trusted computer and avoid shared browsers.

### Implementation and attribution

The team started the prototype for Build Weekend, scoped the cancellation workflow and chose the workshop use case. The first local implementation and wallet records date to December 19. No pre-event application code was identified. Codex generated substantial portions of the Flask routes, templates, tests, replay and documentation, and assisted with the original testnet walkthrough. The demo video is supplied separately.

- [app.py](app.py) owns the SQLite ledger, access controls and routes. [zcash.py](zcash.py) implements request formatting and address screening using [ZIP 316](https://zips.z.cash/zip-0316), [BIP 173](https://bips.dev/173/) and [BIP 350](https://bips.dev/350/).
- [replay.py](replay.py) and [test_app.py](test_app.py) use public address examples from [ZIP 321](https://zips.z.cash/zip-0321) and [Nozy's testnet notes](https://github.com/LEONINE-DAO/Nozy-wallet/blob/master/docs/reference/IRONWOOD_WALLET_READINESS.md). Never send funds to example addresses.
- Reused tools include [Flask](https://flask.palletsprojects.com/), [qrcode](https://github.com/lincolnloop/python-qrcode), Python's standard library, SQLite and the external Zingo wallet.
