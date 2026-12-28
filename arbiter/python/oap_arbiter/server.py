# Copyright 2026 The Open Allocation Protocol Authors
# SPDX-License-Identifier: Apache-2.0
"""HTTP front of the reference arbiter.

It serves the part of the Universal Scheduling Protocol (USP) that the OAP
profile maps (availability, holds, bookings, cancel, reschedule), the
additions of the profile (evidence, outcome lookup, annotations, chains, request deadlines) and, only when asked with
--test-control, the fault interface the conformance checker uses.

It is not a complete USP business: no catalog feed, no payments, no webhooks,
no request authentication (only an optional shared token for annotations). Do not put it in front of real customers.
"""
from __future__ import annotations

import argparse
import hmac
import json
import re
import threading
from urllib.parse import unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .core import PROFILE, Arbiter, Invalid, Refused, Register, Stale, _iso
from . import signing

USP_VERSION = "2026-08-20"
DEMO_CATALOG = {
    "svc_court_001": {"type": "appointment", "slots": {f"slot_20270115_{h:02d}00": 1 for h in range(9, 21)}},
    "svc_class_001": {"type": "group", "slots": {"slot_20270115_1800": 8}},
}


class Node:
    """One store and the arbiter instance that currently holds its lease."""

    def __init__(self, path=None, fence=True, hold_ttl=420, catalog=None, signer=None,
                 request_window=900, retention=30 * 86400, annotate_window=3600,
                 connector_token=None):
        self.request_window, self.retention = request_window, retention
        self.connector_token = connector_token
        self.register = Register(path, fence=fence, annotate_window=annotate_window)
        self.catalog = catalog or json.loads(json.dumps(DEMO_CATALOG))
        self.hold_ttl = hold_ttl
        self.offset = 0.0  # test control: seconds added to the clock
        self.signer = signer
        self.previous = None
        self.current = self._instance()

    def clock(self):
        import time
        return time.time() + self.offset

    def _instance(self):
        return Arbiter(self.register, self.catalog, self.hold_ttl, self.clock,
                       request_window=self.request_window, retention=self.retention)

    def takeover(self):
        """A new instance takes the lease. The old one is not told."""
        self.previous, self.current = self.current, self._instance()
        return self.current.epoch


def envelope(**body):
    caps = {"dev.usp-protocol.services.availability": [{"version": USP_VERSION}]}
    return {"usp": {"version": USP_VERSION, "capabilities": caps}, **body}


def hold_view(h):
    return {"id": h["id"], "slot_id": h["slot_id"], "service_id": h["service_id"],
            "spots": h["spots"], "expires_at": _iso(h["expires"]), "status": h["status"]}


def booking_view(b):
    view = {"id": b["id"], "service_id": b["service_id"], "slot_id": b["slot_id"],
            "status": b["status"], "party_size": b["party_size"],
            "created_at": b["created"], "updated_at": b["updated"]}
    if "cancellation" in b:
        view["cancellation"] = b["cancellation"]
    return view


ROUTES = []


def route(method, pattern):
    def register(fn):
        ROUTES.append((method, re.compile("^" + pattern + "$"), fn))
        return fn
    return register


@route("GET", r"/\.well-known/usp")
def profile(node, arb, req):
    body = {"version": USP_VERSION, "capabilities": {
        "dev.usp-protocol.services.availability": [{"version": USP_VERSION, "holds": True}],
        "dev.usp-protocol.services.booking": [{"version": USP_VERSION}]},
        "oap": {"profile": PROFILE, "guarantee": "software", "epoch": arb.epoch,
                "request_window_seconds": arb.request_window,
                "operation_retention_seconds": arb.retention,
                "annotations": True,
                "annotation_window_seconds": node.register.annotate_window,
                "annotation_authentication": "bearer" if node.connector_token else "none",
                "test_control": bool(req.server.test_control)}}
    if node.signer:
        body["keys"] = [node.signer.jwk]
    return 200, body


@route("POST", r"/availability/query")
def query(node, arb, req):
    return 200, envelope(slots=arb.availability(req.body.get("service_id")))


@route("POST", r"/availability/holds")
def hold(node, arb, req):
    h = arb.hold(req.body.get("service_id"), req.body.get("slot_id"),
                 int(req.body.get("spots", 1)), req.key, req.not_after)
    return 200, envelope(hold=hold_view(h), allocation=arb.allocation([h["op"]]))


@route("DELETE", r"/availability/holds/([^/]+)")
def release(node, arb, req, hold_id):
    h = arb.release(hold_id)
    return 200, envelope(hold=hold_view(h), allocation=arb.allocation([h["op"]]))


@route("GET", r"/availability/holds/([^/]+)/allocation")
def hold_evidence(node, arb, req, hold_id):
    return 200, arb.evidence([arb.get_hold(hold_id)["op"]])


@route("POST", r"/bookings")
def book(node, arb, req):
    b = arb.book(req.body.get("service_id"), req.body.get("slot_id"), req.body.get("hold_id"),
                 int(req.body.get("party_size", 1)), req.key, req.not_after)
    return 200, envelope(booking=booking_view(b), allocation=arb.allocation(b["ops"]))


@route("GET", r"/bookings/([^/]+)")
def get_booking(node, arb, req, booking_id):
    b = arb.get_booking(booking_id)
    return 200, envelope(booking=booking_view(b), allocation=arb.allocation(b["ops"]))


@route("POST", r"/bookings/([^/]+)/cancel")
def cancel(node, arb, req, booking_id):
    b = arb.cancel(booking_id, req.key, req.body.get("reason"), req.body.get("canceled_by", "buyer"))
    return 200, envelope(booking=booking_view(b), allocation=arb.allocation(b["ops"]))


@route("POST", r"/bookings/([^/]+)/reschedule")
def reschedule(node, arb, req, booking_id):
    b = arb.reschedule(booking_id, req.body.get("slot_id"), req.body.get("hold_id"), req.key, req.not_after)
    return 200, envelope(booking=booking_view(b), allocation=arb.allocation(b["ops"]))


@route("GET", r"/bookings/([^/]+)/allocation")
def booking_evidence(node, arb, req, booking_id):
    return 200, arb.evidence(arb.get_booking(booking_id)["ops"])


@route("GET", r"/operations/([^/]+)/allocation")
def operation_lookup(node, arb, req, op_id):
    return 200, arb.lookup(unquote(op_id))


@route("POST", r"/operations/([^/]+)/annotations")
def annotate(node, arb, req, op_id):
    if node.connector_token:
        given = req.headers.get("Authorization") or ""
        if not hmac.compare_digest(given.encode(), ("Bearer " + node.connector_token).encode()):
            raise Invalid("unauthorized", "Annotations are accepted only from the owner's connector.", 401)
    return 200, arb.annotate(unquote(op_id), req.body, req.key)


@route("POST", r"/chains")
def chain_prepare(node, arb, req):
    c = arb.chain_prepare(req.body.get("items", []), req.body.get("deadline"), req.key, req.not_after)
    return 201, arb.chain_view(c)


@route("GET", r"/chains/([^/]+)")
def chain_get(node, arb, req, chain_id):
    return 200, arb.chain_view(arb.get_chain(chain_id))


@route("POST", r"/chains/([^/]+)/(commit|abort|cancel)")
def chain_decide(node, arb, req, chain_id, decision):
    return 200, arb.chain_view(arb.chain_decide(chain_id, decision))


# ----- fault interface for the conformance checker (only with --test-control) --

@route("POST", r"/_oap/test/slots")
def test_slots(node, arb, req):
    service = node.catalog.setdefault(req.body["service_id"], {"type": "appointment", "slots": {}})
    for slot_id in req.body["slots"]:
        service["slots"][slot_id] = int(req.body.get("capacity", 1))
    return 200, {"ok": True}


@route("POST", r"/_oap/test/clock")
def test_clock(node, arb, req):
    node.offset += float(req.body["advance_seconds"])
    return 200, {"ok": True}


@route("POST", r"/_oap/test/takeover")
def test_takeover(node, arb, req):
    return 200, {"epoch": node.takeover()}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status, body, sign=False):
        raw = json.dumps(body, separators=(",", ":")).encode()
        self.send_response(status)
        ctype = "application/json" if status < 400 else "application/problem+json"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        node = self.server.node
        if sign and node.signer:
            for name, value in node.signer.sign_response(status, ctype, raw, self.path).items():
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self, method):
        node = self.server.node
        length = int(self.headers.get("Content-Length") or 0)
        try:
            self.body = json.loads(self.rfile.read(length) or b"{}") if length else {}
        except ValueError:
            return self._send(400, {"code": "validation_error", "status": 400, "title": "Invalid JSON"})
        self.key = self.headers.get("Idempotency-Key")
        self.not_after = self.headers.get("OAP-Not-After")
        path = self.path.split("?")[0]
        if path.startswith("/_oap/test/") and not self.server.test_control:
            return self._send(404, {"code": "not_found", "status": 404, "title": "Not found"})
        # Test control: address the instance that was replaced, as a late client would.
        arb = node.current
        if self.server.test_control and self.headers.get("OAP-Test-Instance") == "previous":
            arb = node.previous or node.current
        for m, pattern, fn in ROUTES:
            match = pattern.match(path)
            if m == method and match:
                try:
                    status, body = fn(node, arb, self, *match.groups())
                    return self._send(status, body, sign=path.endswith("/allocation"))
                except Refused as r:  # a business outcome: HTTP 200 with a message (USP 4.3.2)
                    return self._send(200, {"usp": {"version": USP_VERSION, "capabilities": {}},
                                            "messages": [{"type": "error", "code": r.code,
                                                          "content": r.content, "severity": "recoverable"}]})
                except Invalid as e:
                    return self._send(e.status, {"code": e.code, "status": e.status, "title": e.detail})
                except Stale:
                    return self._send(503, {"code": "stale_epoch", "status": 503,
                                            "title": "This instance has been replaced. Retry."})
                except (KeyError, TypeError, ValueError) as e:
                    return self._send(400, {"code": "validation_error", "status": 400, "title": str(e)})
        return self._send(404, {"code": "not_found", "status": 404, "title": "Not found"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_DELETE(self):
        self._handle("DELETE")


class Server(ThreadingHTTPServer):
    request_queue_size = 256  # agents arrive in bursts
    daemon_threads = True


def make_server(host="127.0.0.1", port=8377, **options):
    test_control = options.pop("test_control", False)
    server = Server((host, port), Handler)
    server.node = Node(**options)
    server.test_control = test_control
    return server


def main(argv=None):
    p = argparse.ArgumentParser(prog="oap-arbiter", description=__doc__.split("\n\n")[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8377)
    p.add_argument("--data", help="file of the register (JSON lines). In memory if omitted.")
    p.add_argument("--catalog", help="JSON file: {service_id: {type, slots: {slot_id: capacity}}}")
    p.add_argument("--hold-ttl", type=int, default=420, help="seconds a hold lasts (default 420)")
    p.add_argument("--request-window", type=int, default=900,
                   help="how far ahead OAP-Not-After may be set, in seconds (default 900)")
    p.add_argument("--retention", type=int, default=30 * 86400,
                   help="declared retention of finished operations, in seconds (default 30 days)")
    p.add_argument("--annotate-window", type=int, default=3600,
                   help="seconds a cancelled operation still takes annotations (default 3600)")
    p.add_argument("--connector-token",
                   help="shared token the connector sends as 'Authorization: Bearer' to annotate. "
                        "Without it, anyone who reaches the arbiter can annotate.")
    p.add_argument("--sign", action="store_true", help="sign evidence responses (needs 'cryptography')")
    p.add_argument("--test-control", action="store_true", help="expose the fault interface under /_oap/test/")
    p.add_argument("--no-fence", action="store_true",
                   help="turn the fence off. Only to show that the checker then finds a double allocation.")
    a = p.parse_args(argv)
    catalog = json.load(open(a.catalog, encoding="utf-8")) if a.catalog else None
    server = make_server(a.host, a.port, path=a.data, fence=not a.no_fence, hold_ttl=a.hold_ttl,
                         request_window=a.request_window, retention=a.retention,
                         annotate_window=a.annotate_window, connector_token=a.connector_token,
                         catalog=catalog, signer=signing.Signer() if a.sign else None,
                         test_control=a.test_control)
    print(f"OAP reference arbiter ({PROFILE}) on http://{a.host}:{a.port}  epoch {server.node.current.epoch}"
          + ("  FENCE OFF" if a.no_fence else ""), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
