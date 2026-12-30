"""A stand-in for Razorpay's refund API that can be told to misbehave.

It copies the refund calls in Razorpay's SDK documentation, and no real money or key
is involved. It forgets everything when it stops.
https://github.com/razorpay/razorpay-python/blob/master/documents/refund.md
"""

import argparse
import base64
import json
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum, auto
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from shortstop.config import Settings
from shortstop.models import Payment

FAKE_KEY = "rzp_test_fake"
FAKE_SECRET = "fake-secret"

REFUND = re.compile(r"/v1/payments/([\w-]+)/refund(s?)")


class Fault(Enum):
    LOST_REPLY = auto()  # The refund is made, but the answer never comes back.
    NEVER_ARRIVED = auto()
    ERROR_AFTER = auto()  # The refund is made, but the answer is a server error.
    NONSENSE = auto()  # The refund is made, but the answer is about another one.
    REFUSED = auto()
    CRASH_AFTER = auto()  # Our own program dies once the refund is made.
    CRASH_BEFORE = auto()


class Crash(BaseException):
    """Our program dying. Nothing may catch this, just as nothing catches a kill."""


class FakeRazorpay:
    def __init__(self, payments: dict[str, int]) -> None:
        self.payments = payments
        self.refunds: list[dict[str, Any]] = []
        self.by_key: dict[str, tuple[object, dict[str, Any]]] = {}
        self.disputes: list[dict[str, Any]] = []
        # Used up one at a time, by the next refund requests.
        self.faults: list[Fault] = []
        self.lookups_fail = False
        self.ignores_idempotency = False
        # Seconds that the real server waits before it answers.
        self.reply_delay = 0.0
        self.requests = 0
        self.lock = Lock()

    def transport(self) -> httpx.MockTransport:
        """Use the fake inside a test, without a network."""
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        with self.lock:
            self.requests += 1
            good = base64.b64encode(f"{FAKE_KEY}:{FAKE_SECRET}".encode()).decode()
            if request.headers.get("authorization") != f"Basic {good}":
                return problem(401, "Authentication failed")
            if (request.method, request.url.path) == ("GET", "/v1/disputes"):
                return listed(self.disputes)
            path = REFUND.fullmatch(request.url.path)
            if path is None:
                return problem(404, "The requested URL was not found")
            payment_id, listing = path.groups()
            if request.method == "GET" and listing:
                if self.lookups_fail:
                    return problem(502, "Bad gateway")
                return self.list_refunds(payment_id)
            if request.method == "POST" and not listing:
                return self.misbehave(request, payment_id)
            return problem(404, "The requested URL was not found")

    def misbehave(self, request: httpx.Request, payment_id: str) -> httpx.Response:
        fault = self.faults.pop(0) if self.faults else None
        match fault:
            case Fault.NEVER_ARRIVED:
                raise httpx.ConnectTimeout("the fake never got this")
            case Fault.CRASH_BEFORE:
                raise Crash
            case Fault.REFUSED:
                return problem(400, "The fake was told to refuse this")
        response = self.make_refund(request, payment_id)
        match fault:
            case Fault.LOST_REPLY:
                raise httpx.ReadTimeout("the fake lost this reply")
            case Fault.ERROR_AFTER:
                return problem(500, "Something went wrong")
            case Fault.NONSENSE:
                return httpx.Response(200, json={"id": "rfnd_other", "amount": 1})
            case Fault.CRASH_AFTER:
                raise Crash
        return response

    def make_refund(self, request: httpx.Request, payment_id: str) -> httpx.Response:
        body = json.loads(request.content)
        key = request.headers.get("x-refund-idempotency")
        if key and not self.ignores_idempotency and key in self.by_key:
            earlier, made = self.by_key[key]
            if earlier != (payment_id, body):
                return problem(409, "A different request used this idempotency key")
            return httpx.Response(200, json=made)

        amount = body.get("amount")
        if payment_id not in self.payments:
            return problem(400, "The id provided does not exist")
        if type(amount) is not int or amount < 1:
            return problem(400, "The amount must be a whole number of paise")
        refunded = sum(r["amount"] for r in self.of(payment_id))
        if amount > self.payments[payment_id] - refunded:
            return problem(400, "The refund amount is greater than the amount left")

        refund = {
            "id": f"rfnd_{uuid4().hex[:14]}",
            "entity": "refund",
            "amount": amount,
            "currency": "INR",
            "payment_id": payment_id,
            "notes": body.get("notes", []),
            "receipt": body.get("receipt"),
            "acquirer_data": {"arn": None},
            "created_at": int(time.time()),
            "batch_id": None,
            "status": "processed",
            "speed_processed": "normal",
            "speed_requested": body.get("speed", "normal"),
        }
        self.refunds.append(refund)
        if key:
            self.by_key[key] = ((payment_id, body), refund)
        return httpx.Response(200, json=refund)

    def list_refunds(self, payment_id: str) -> httpx.Response:
        return listed(self.of(payment_id))

    def of(self, payment_id: str) -> list[dict[str, Any]]:
        return [r for r in self.refunds if r["payment_id"] == payment_id]


def listed(items: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(
        200, json={"entity": "collection", "count": len(items), "items": items}
    )


def problem(status: int, description: str) -> httpx.Response:
    code = "SERVER_ERROR" if status >= 500 else "BAD_REQUEST_ERROR"
    return httpx.Response(
        status, json={"error": {"code": code, "description": description}}
    )


# --- As a real server ---------------------------------------------------------------


@contextmanager
def serve(fake: FakeRazorpay, port: int) -> Iterator[int]:
    """Run the fake on this computer only. Gives back the port."""

    class Handler(BaseHTTPRequestHandler):
        def answer(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            response = fake.handle(
                httpx.Request(
                    self.command,
                    f"http://fake{self.path}",
                    headers=dict(self.headers.items()),
                    content=self.rfile.read(length),
                )
            )
            time.sleep(fake.reply_delay)
            self.send_response(response.status_code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        do_GET = do_POST = answer

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a fake Razorpay.")
    parser.add_argument("--port", type=int, default=8090)
    options = parser.parse_args()
    engine = create_engine(Settings().database_url)
    with Session(engine) as session:
        rows = session.execute(select(Payment.id, Payment.amount_paise))
        payments = {payment_id: amount for payment_id, amount in rows}
    engine.dispose()
    with serve(FakeRazorpay(payments), options.port) as port:
        print(f"Fake Razorpay on http://localhost:{port}, {len(payments)} payments.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
