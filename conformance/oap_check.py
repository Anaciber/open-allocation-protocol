#!/usr/bin/env python3
# Copyright 2026 The Open Allocation Protocol Authors
# SPDX-License-Identifier: Apache-2.0
"""oap-check: drive a running scheduling server and check that no slot is allocated twice.

It speaks the Universal Scheduling Protocol (USP) REST binding, so the first
group of checks runs against any USP business that supports holds. The second
group needs the OAP profile. The third needs the fault interface described in
conformance/README.md, which a server exposes only in test builds.

    python oap_check.py --base-url http://127.0.0.1:8377 --test-control
    python oap_check.py --base-url https://business.example --service-id svc_1 --slots s1,s2,s3

Standard library only. Signature checks also need the 'cryptography' package.
The checker writes holds and bookings: point it at a test system.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

CHECKS = []
LEGAL = {("free", "held"), ("cancelled", "held"), ("held", "committed"), ("held", "free"),
         ("committed", "cancelled"), ("free", "prepared"), ("cancelled", "prepared"),
         ("prepared", "committed"), ("prepared", "free")}


class Skip(Exception):
    pass


class Fail(Exception):
    pass


def check(ident, level, title, slots=0, ref=""):
    def register(fn):
        CHECKS.append({"id": ident, "level": level, "title": title, "slots": slots, "ref": ref, "fn": fn})
        return fn
    return register


def expect(condition, message):
    if not condition:
        raise Fail(message)


class Client:
    def __init__(self, base, timeout=30):
        self.base, self.timeout = base.rstrip("/"), timeout

    def call(self, method, path, body=None, key=None, previous=False):
        headers = {"Content-Type": "application/json", "USP-Agent": 'profile="https://oap-check.invalid/profile.json"'}
        if key:
            headers["Idempotency-Key"] = key
        if previous:
            headers["OAP-Test-Instance"] = "previous"
        data = json.dumps(body).encode() if body is not None else (b"{}" if method == "POST" else None)
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    status, raw, got = r.status, r.read(), dict(r.headers)
                break
            except urllib.error.HTTPError as e:
                status, raw, got = e.code, e.read(), dict(e.headers)
                break
            except (ConnectionError, urllib.error.URLError):
                # A dropped connection is retried with the same Idempotency-Key,
                # which is exactly what an agent does. The outcome must not change.
                if attempt == 3:
                    raise
                time.sleep(0.05 * (attempt + 1))
        try:
            parsed = json.loads(raw) if raw else {}
        except ValueError:
            parsed = {}
        return Response(status, got, parsed, raw, path)


class Response:
    def __init__(self, status, headers, body, raw, path):
        self.status, self.headers, self.body, self.raw, self.path = status, headers, body, raw, path

    @property
    def code(self):
        """The business outcome code, the protocol error code, or None on success."""
        for message in self.body.get("messages", []):
            if message.get("type") == "error":
                return message.get("code")
        if self.status >= 400:
            return self.body.get("code") or f"http_{self.status}"
        return None

    def get(self, name):
        return self.body.get(name) if self.code is None else None


def key():
    return str(uuid.uuid4())


def race(n, fn):
    """Run fn(i) in n threads released together. Returns the results in order."""
    results, gate = [None] * n, threading.Barrier(n)

    def run(i):
        gate.wait()
        results[i] = fn(i)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


class Run:
    def __init__(self, client, service, slots, control, wait_expiry):
        self.c, self.service, self.free_slots = client, service, list(slots)
        self.control, self.wait_expiry = control, wait_expiry
        self.profile = client.call("GET", "/.well-known/usp").body

    def slot(self):
        return self.free_slots.pop()

    def hold(self, slot, k=None, spots=1, **kw):
        return self.c.call("POST", "/availability/holds",
                           {"service_id": self.service, "slot_id": slot, "spots": spots}, k or key(), **kw)

    def book(self, slot, hold_id=None, k=None, **kw):
        body = {"service_id": self.service, "slot_id": slot, "party_size": 1,
                "buyer": {"first_name": "Check", "last_name": "Runner", "email": "check@example.com"}}
        if hold_id:
            body["hold_id"] = hold_id
        return self.c.call("POST", "/bookings", body, k, **kw)

    def must_hold(self, slot, k=None):
        r = self.hold(slot, k)
        expect(r.get("hold") and r.body["hold"]["status"] == "active",
               f"could not hold a slot that should be free: {r.code or r.body}")
        return r.body["hold"]

    def must_book(self, slot):
        h = self.must_hold(slot)
        r = self.book(slot, h["id"])
        expect(r.get("booking"), f"could not book a held slot: {r.code or r.body}")
        return r.body["booking"]

    def takeover(self):
        if not self.control:
            raise Skip("needs the fault interface (--test-control)")
        r = self.c.call("POST", "/_oap/test/takeover")
        expect(r.status == 200, "the fault interface refused the takeover")
        return r.body["epoch"]

    def needs_profile(self):
        if "oap" not in self.profile and not self.control:
            raise Skip("the server does not declare the OAP profile")


# ----- group 1: any USP business with holds -------------------------------------

@check("U1", "usp", "One active hold per slot when many agents ask at once", 1, "USP 4.2 · OAP rule 1")
def u1(run):
    slot = run.slot()
    results = race(32, lambda i: run.hold(slot))
    active = [r for r in results if r.get("hold") and r.body["hold"]["status"] == "active"]
    expect(len(active) == 1, f"{len(active)} active holds on one slot")
    wrong = {r.code for r in results if r not in active} - {"slot_unavailable"}
    expect(not wrong, f"losers got {sorted(map(str, wrong))} instead of slot_unavailable")


@check("U2", "usp", "A repeated hold request returns the first hold", 1, "USP 9.1.1 · OAP rule 3")
def u2(run):
    slot, k = run.slot(), key()
    results = race(8, lambda i: run.hold(slot, k)) + [run.hold(slot, k)]
    ids = {r.body["hold"]["id"] for r in results if r.get("hold")}
    expect(len(ids) == 1 and all(r.get("hold") for r in results),
           f"replays of one request gave {len(ids)} holds and {[r.code for r in results if r.code]}")


@check("U3", "usp", "The same key with other parameters is rejected", 2, "USP 9.1.1")
def u3(run):
    first, second, k = run.slot(), run.slot(), key()
    run.must_hold(first, k)
    r = run.hold(second, k)
    expect(r.status == 409 and not r.get("hold"), f"expected 409, got {r.status} {r.code}")


@check("U4", "usp", "A released slot can be held again, and release can be repeated", 1, "USP 4.3.3")
def u4(run):
    slot = run.slot()
    h = run.must_hold(slot)
    for _ in range(2):
        r = run.c.call("DELETE", f"/availability/holds/{h['id']}")
        expect(r.get("hold") and r.body["hold"]["status"] == "released", f"release gave {r.code or r.body}")
    run.must_hold(slot)


@check("U5", "usp", "One booking per hold when the confirm is retried at once", 1, "USP 4.2.1 · OAP rule 3")
def u5(run):
    slot = run.slot()
    h = run.must_hold(slot)
    results = race(16, lambda i: run.book(slot, h["id"]))
    ids = {r.body["booking"]["id"] for r in results if r.get("booking")}
    expect(len(ids) == 1 and all(r.get("booking") for r in results),
           f"{len(ids)} bookings from one hold; errors {[r.code for r in results if r.code]}")


@check("U6", "usp", "A booking without a hold cannot take a held slot", 1, "USP 5.3.1")
def u6(run):
    slot = run.slot()
    run.must_hold(slot)
    r = run.book(slot, k=key())
    expect(r.code == "slot_unavailable", f"expected slot_unavailable, got {r.code or 'a booking'}")


@check("U7", "usp", "Cancelling a booking frees its slot", 1, "USP 5.3.5")
def u7(run):
    slot = run.slot()
    b = run.must_book(slot)
    expect(run.hold(slot).code == "slot_unavailable", "a booked slot could be held")
    r = run.c.call("POST", f"/bookings/{b['id']}/cancel", {"reason": "check"}, key())
    expect(r.get("booking") and r.body["booking"]["status"] == "canceled", f"cancel gave {r.code or r.body}")
    run.must_hold(slot)


@check("U8", "usp", "Reschedule moves the booking, or leaves it where it was", 3, "USP 5.3.6")
def u8(run):
    origin, taken, target = run.slot(), run.slot(), run.slot()
    b = run.must_book(origin)
    run.must_hold(taken)
    r = run.c.call("POST", f"/bookings/{b['id']}/reschedule", {"slot_id": taken}, key())
    expect(r.code == "slot_unavailable", f"reschedule onto a held slot gave {r.code or 'success'}")
    expect(run.hold(origin).code == "slot_unavailable", "a failed reschedule released the original slot")
    r = run.c.call("POST", f"/bookings/{b['id']}/reschedule", {"slot_id": target}, key())
    expect(r.get("booking") and r.body["booking"]["slot_id"] == target, f"reschedule gave {r.code or r.body}")
    expect(r.body["booking"]["id"] == b["id"], "reschedule changed the booking id")
    expect(run.hold(target).code == "slot_unavailable", "the new slot can still be held")
    run.must_hold(origin)


@check("U9", "usp", "A lapsed hold frees the slot and cannot be converted", 1, "USP 4.2.1")
def u9(run):
    slot = run.slot()
    h = run.must_hold(slot)
    if run.control:
        run.c.call("POST", "/_oap/test/clock", {"advance_seconds": 3600})
    elif run.wait_expiry:
        time.sleep(run.wait_expiry)
    else:
        raise Skip("needs the fault interface, or --wait-expiry SECONDS")
    run.must_hold(slot)
    r = run.book(slot, h["id"])
    expect(r.code in ("slot_unavailable", "hold_expired"), f"a lapsed hold was converted: {r.code or r.body}")


# ----- group 2: the OAP profile --------------------------------------------------

@check("P1", "profile", "An operation identifier never holds twice", 1, "OAP rule 3 · profile 2.5")
def p1(run):
    run.needs_profile()
    slot, k = run.slot(), key()
    h = run.must_hold(slot, k)
    run.c.call("DELETE", f"/availability/holds/{h['id']}")
    r = run.hold(slot, k)
    expect(r.get("hold") and r.body["hold"]["id"] == h["id"] and r.body["hold"]["status"] != "active",
           "a released operation identifier held the slot again")


@check("P2", "profile", "Responses carry the record that decided them", 1, "profile 4")
def p2(run):
    run.needs_profile()
    slot = run.slot()
    r = run.hold(slot)
    a = r.body.get("allocation")
    expect(a, "no allocation object in the hold response")
    expect((a["from"], a["to"]) in LEGAL and a["to"] == "held", f"unexpected transition {a['from']} -> {a['to']}")
    r2 = run.book(slot, r.body["hold"]["id"])
    b = r2.body.get("allocation")
    expect(b and b["to"] == "committed" and b["seq"] == a["seq"] + 1 and b["epoch"] >= a["epoch"],
           f"the confirm record does not follow the hold record: {a} then {b}")


@check("P3", "profile", "Evidence is a legal, gapless path of records", 1, "profile 7.1 · OAP 4")
def p3(run):
    run.needs_profile()
    slot = run.slot()
    b = run.must_book(slot)
    run.c.call("POST", f"/bookings/{b['id']}/cancel", {}, key())
    r = run.c.call("GET", f"/bookings/{b['id']}/allocation")
    expect(r.status == 200 and r.body.get("records"), f"no evidence: {r.status}")
    records = r.body["records"]
    for prev, rec in zip(records, records[1:]):
        expect(rec["seq"] == prev["seq"] + 1 and rec["from"] == prev["to"] and rec["epoch"] >= prev["epoch"],
               f"records do not chain: {prev} then {rec}")
    expect(all((x["from"], x["to"]) in LEGAL for x in records), "a record is not a transition of the protocol")
    expect([x["to"] for x in records] == ["held", "committed", "cancelled"], f"unexpected path {records}")
    keys = run.profile.get("keys")
    if keys:
        try:
            sys.path.insert(0, run.signing_path)
            from oap_arbiter.signing import verify_response
        except ImportError:
            return "signature not checked: verifier not importable"
        try:
            expect(verify_response(keys, r.status, r.headers, r.raw, r.path), "evidence is not signed")
        except ImportError:
            return "signature not checked: install 'cryptography'"
        except Exception as e:  # noqa: BLE001 - any verification error is a failure
            raise Fail(f"bad signature on evidence: {e}") from None
        return "signature verified"
    return "unsigned (the server publishes no keys)"


@check("P4", "profile", "A chain commits every slot or none", 4, "OAP rules 9 to 14 · profile 7.2")
def p4(run):
    run.needs_profile()
    a, b, c, d = (run.slot() for _ in range(4))
    item = lambda s: {"service_id": run.service, "slot_id": s}
    run.must_hold(b)
    r = run.c.call("POST", "/chains", {"items": [item(a), item(b)], "deadline": "2030-01-01T00:00:00Z"}, key())
    if r.status == 404:
        raise Skip("the server does not offer chains")
    expect(r.status == 201 and not r.body["committed"], f"chain over a taken slot gave {r.status} {r.body}")
    chain = r.body["id"]
    commit = run.c.call("POST", f"/chains/{chain}/commit", key=key())
    expect(commit.status == 409, "a chain with a missing slot accepted a commit decision")
    run.c.call("POST", f"/chains/{chain}/abort", key=key())
    run.must_hold(a)  # nothing of the failed chain is left behind
    r = run.c.call("POST", "/chains", {"items": [item(c), item(d)], "deadline": "2030-01-01T00:00:00Z"}, key())
    chain = r.body["id"]
    if run.control:  # rule 12: prepared slots do not lapse
        run.c.call("POST", "/_oap/test/clock", {"advance_seconds": 86400})
    expect(run.hold(c).code == "slot_unavailable", "a prepared slot could be held")
    r = run.c.call("POST", f"/chains/{chain}/commit", key=key())
    expect(r.status == 200 and r.body["committed"], f"commit gave {r.status} {r.body}")
    expect(run.c.call("POST", f"/chains/{chain}/abort", key=key()).status == 409, "a commit was turned into an abort")
    expect(run.hold(d).code == "slot_unavailable", "a committed slot could be held")
    run.c.call("POST", f"/chains/{chain}/cancel", key=key())
    run.must_hold(c)
    run.must_hold(d)


# ----- group 3: faults (needs the fault interface) --------------------------------

@check("F1", "fault", "A replaced instance cannot hold a slot", 1, "OAP rule 1 · model OapRegister")
def f1(run):
    slot = run.slot()
    run.takeover()
    winner = run.must_hold(slot)
    late = run.hold(slot, previous=True)
    expect(not late.get("hold"), "DOUBLE ALLOCATION: the replaced instance granted a second hold on the slot")
    r = run.book(slot, winner["id"])
    expect(r.get("booking"), "the hold of the instance in charge was lost")


@check("F2", "fault", "A replaced instance cannot confirm late", 1, "OAP rule 1 · model OapRegisterNoFence")
def f2(run):
    slot = run.slot()
    old_hold = run.must_hold(slot)
    run.takeover()
    run.c.call("DELETE", f"/availability/holds/{old_hold['id']}")
    new = run.must_book(slot)
    late = run.book(slot, old_hold["id"], previous=True)
    expect(not late.get("booking") or late.body["booking"]["id"] == new["id"],
           "DOUBLE ALLOCATION: a late confirm by the replaced instance produced a second booking")
    r = run.c.call("GET", f"/bookings/{new['id']}")
    expect(r.get("booking") and r.body["booking"]["status"] == "confirmed", "the booking in force was disturbed")


@check("F3", "fault", "What was acknowledged survives a takeover", 2, "OAP rule 2 · CommitStable")
def f3(run):
    held, booked = run.slot(), run.slot()
    h = run.must_hold(held)
    b = run.must_book(booked)
    before = run.c.call("GET", f"/bookings/{b['id']}/allocation").body.get("records")
    run.takeover()
    expect(run.hold(booked).code == "slot_unavailable", "a booking disappeared after the takeover")
    expect(run.hold(held).code == "slot_unavailable", "a hold disappeared after the takeover")
    r = run.book(held, h["id"])
    expect(r.get("booking"), f"a hold granted before the takeover could not be confirmed: {r.code}")
    after = run.c.call("GET", f"/bookings/{b['id']}/allocation").body.get("records")
    expect(before == after, "the records of a booking changed across the takeover")


@check("F4", "fault", "Each takeover raises the epoch, and the log goes on from where it was", 1,
       "OAP 1, lease directory")
def f4(run):
    slot = run.slot()
    first = run.hold(slot)
    before = first.body.get("allocation")
    if not before:
        raise Skip("the server returns no allocation object")
    epoch = run.takeover()
    after = run.book(slot, first.body["hold"]["id"]).body.get("allocation")
    expect(epoch > before["epoch"], f"the epoch did not grow: {before['epoch']} then {epoch}")
    expect(after and after["epoch"] == epoch and after["seq"] == before["seq"] + 1,
           f"the record after the takeover does not continue the log: {before} then {after}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="oap-check", description=__doc__.split("\n\n")[0])
    p.add_argument("--base-url", required=True)
    p.add_argument("--service-id", help="an appointment-type service (one unit per slot)")
    p.add_argument("--slots", help="comma-separated free slots of that service; 24 for a full run")
    p.add_argument("--test-control", action="store_true", help="use the fault interface under /_oap/test/")
    p.add_argument("--wait-expiry", type=int, metavar="SECONDS", help="wait this long for a hold to lapse (U9)")
    p.add_argument("--only", help="comma-separated check ids")
    p.add_argument("--must-fail", help="comma-separated ids: succeed only if exactly these fail")
    p.add_argument("--json", help="write the report to this file")
    a = p.parse_args(argv)

    client = Client(a.base_url)
    service, slots = a.service_id, a.slots.split(",") if a.slots else []
    if a.test_control:
        service = service or "svc_check_" + uuid.uuid4().hex[:8]
        slots = [f"slot_{i:03d}" for i in range(40)]
        r = client.call("POST", "/_oap/test/slots", {"service_id": service, "slots": slots, "capacity": 1})
        if r.status != 200:
            sys.exit("The server does not expose the fault interface (/_oap/test/). Start it with --test-control.")
    if not service or not slots:
        sys.exit("Give --service-id and --slots, or --test-control.")
    run = Run(client, service, slots, a.test_control, a.wait_expiry)
    import os
    run.signing_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "arbiter", "python")

    only = set(a.only.split(",")) if a.only else None
    report, failed = [], []
    print(f"oap-check against {a.base_url}  (service {service})\n")
    for c in CHECKS:
        if only and c["id"] not in only:
            continue
        note = ""
        try:
            if len(run.free_slots) < c["slots"]:
                raise Skip(f"needs {c['slots']} free slots")
            note = c["fn"](run) or ""
            result = "pass"
        except Skip as s:
            result, note = "skip", str(s)
        except Fail as f:
            result, note = "FAIL", str(f)
            failed.append(c["id"])
        except Exception as e:  # noqa: BLE001 - report and continue
            result, note = "FAIL", f"{type(e).__name__}: {e}"
            failed.append(c["id"])
        report.append({"id": c["id"], "level": c["level"], "title": c["title"], "ref": c["ref"],
                       "result": result, "note": note})
        print(f"  {result:<4}  {c['id']}  {c['title']}" + (f"\n          {note}" if note else ""))
    counts = {k: sum(r["result"] == k for r in report) for k in ("pass", "FAIL", "skip")}
    print(f"\n{counts['pass']} passed, {counts['FAIL']} failed, {counts['skip']} skipped")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"base_url": a.base_url, "checks": report, "summary": counts}, f, indent=2)
    if a.must_fail is not None:
        wanted = sorted(x for x in a.must_fail.split(",") if x)
        ok = sorted(failed) == wanted
        print(f"expected failures {wanted}: " + ("as expected" if ok else f"got {sorted(failed)}"))
        return 0 if ok else 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
