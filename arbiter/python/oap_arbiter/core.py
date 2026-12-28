# Copyright 2026 The Open Allocation Protocol Authors
# SPDX-License-Identifier: Apache-2.0
"""Register and single-node arbiter for the Open Allocation Protocol, draft 0.4.

This module is written to be read next to spec/OAP-0.4-draft.md. Rule numbers
in the comments are the rule numbers of Section 5 of that document.

It is a reference, not a product: one process, one store, no replication.
Rules 4 to 8 (replicated register) are out of its scope.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone

PROFILE = "oap-usp/0.5"
ANNOTATION_KIND = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}/[0-9]{1,4}$")
ANNOTATION_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
AVAILABLE = ("free", "cancelled")


class Fenced(Exception):
    """The register refused a record (rule 1)."""


class AnnotationRefused(Exception):
    """The register refused an annotation for a reason other than the fence (rules 23 and 24)."""

    def __init__(self, code, detail):
        super().__init__(detail)
        self.code, self.detail = code, detail


class Stale(Exception):
    """This arbiter instance has been replaced and must stop deciding."""


class Refused(Exception):
    """A business outcome: the operation is refused and nothing is written."""

    def __init__(self, code, content):
        super().__init__(content)
        self.code, self.content = code, content


class Invalid(Exception):
    """A malformed or unknown reference (USP `validation_error`), or a 409."""

    def __init__(self, code, detail, status=400):
        super().__init__(detail)
        self.code, self.detail, self.status = code, detail, status


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_time(value):
    """An RFC 3339 time as a timestamp. Python 3.10 does not read a trailing Z."""
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00").replace("z", "+00:00"))
    except (AttributeError, ValueError):
        raise Invalid("validation_error", "OAP-Not-After is not an RFC 3339 time.") from None
    if moment.tzinfo is None:
        raise Invalid("validation_error", "OAP-Not-After needs a time zone offset.")
    return moment.timestamp()


def _timestamp(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _digest(*parts):
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()[:20]


def fingerprint(obj):
    return _digest(json.dumps(obj, sort_keys=True, separators=(",", ":")))


class Register:
    """The durable, ordered log of every resource, and the fence in front of it.

    A record is {epoch, seq, from, from_op, to, op}. `from_op` and `op` are the
    operation identifiers that go with the two states: the specification writes
    them as held(op), prepared(op), committed(op) and cancelled(op).

    With a single store the lease directory lives here too: `grant()` hands out
    the next epoch, and from then on only records of that epoch are accepted.
    """

    def __init__(self, path=None, fence=True, annotate_window=3600):
        self.fence = fence
        self.annotate_window = annotate_window  # seconds an operation takes annotations after its cancellation
        self.annotations = {}  # operation identifier -> list of annotations; not records of any resource
        self.committed = set()  # operations with a persisted commitment
        self.cancelled_at = {}  # operation -> when its cancellation was persisted
        self.epoch = 0
        self.logs = {}  # key -> list of records
        self.refusals = {}  # operation identifier -> (fingerprint, code, content); rule 19
        self.count = 0  # global order of records, used to replay the log
        self._lock = threading.Lock()
        self._file = None
        if path:
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        self._load(json.loads(line))
            self._file = open(path, "a", encoding="utf-8")

    def _load(self, entry):
        if entry["t"] == "lease":
            self.epoch = entry["epoch"]
        elif entry["t"] == "refusal":
            self.refusals[entry["key"]] = (entry["fp"], entry["code"], entry["content"])
        elif entry["t"] == "ann":
            self.annotations.setdefault(entry["op"], []).append(entry["ann"])
        else:
            self.logs.setdefault(entry["key"], []).append(entry["rec"])
            self.count = max(self.count, entry["rec"]["n"])
            self._index(entry["key"], entry["rec"])

    def _index(self, key, rec):
        """What the register needs to know about an operation to accept an annotation."""
        if key.startswith("chain:"):
            return
        if rec["to"] == "committed":
            self.committed.add(rec["op"])
        elif rec["to"] == "cancelled":
            self.cancelled_at.setdefault(rec["op"], _timestamp(rec["at"]))

    def _persist(self, entry):
        if self._file:
            self._file.write(json.dumps(entry, separators=(",", ":")) + "\n")
            self._file.flush()
            os.fsync(self._file.fileno())

    def grant(self):
        """A new lease. Every earlier epoch is fenced off from here on."""
        with self._lock:
            self.epoch += 1
            self._persist({"t": "lease", "epoch": self.epoch})
            return self.epoch

    def last(self, key):
        log = self.logs.get(key)
        return (log[-1]["to"], log[-1]["op"], len(log)) if log else ("free", None, 0)

    def append(self, key, rec):
        """Accept a record, or refuse it. Rule 1 is these three comparisons."""
        with self._lock:
            state, op, length = self.last(key)
            if self.fence and (
                rec["epoch"] != self.epoch
                or rec["seq"] != length + 1
                or (rec["from"], rec["from_op"]) != (state, op)
            ):
                raise Fenced(key)
            self.count += 1
            rec = dict(rec, n=self.count)
            self.logs.setdefault(key, []).append(rec)
            self._persist({"t": "rec", "key": key, "rec": rec})  # rule 2: durable first
            self._index(key, rec)
            return rec

    def annotate(self, op, ann, now):
        """Accept an annotation of an operation, or refuse it. Rules 22 to 26.

        An annotation is not a record: it has its own position (`aseq`) in the
        sequence of the operation and leaves every resource as it was. The three
        checks are made here, against what is persisted, and not by the arbiter
        against its view (the model shows why: OapAnnotate, `AcceptAnn`).
        """
        with self._lock:
            held = self.annotations.get(op, [])
            if self.fence and (ann["epoch"] != self.epoch or ann["aseq"] != len(held) + 1):
                raise Fenced(op)  # rule 22
            if op not in self.committed:
                raise AnnotationRefused("not_committed", "The operation was never committed.")  # rule 23
            cancelled = self.cancelled_at.get(op)
            if cancelled is not None and now > cancelled + self.annotate_window:
                raise AnnotationRefused("annotation_window_closed",
                                        "The operation was cancelled and its annotation window has closed.")
            ann = dict(ann, state="cancelled" if cancelled is not None else "committed")
            self.annotations.setdefault(op, []).append(ann)
            self._persist({"t": "ann", "op": op, "ann": ann})  # rule 26: durable first
            return ann

    def read(self):
        with self._lock:
            return {k: list(v) for k, v in self.logs.items()}

    def keep_refusal(self, key, fp, code, content):
        """Keep a refusal under its operation identifier. It is not a record of any resource."""
        with self._lock:
            if key not in self.refusals:
                self.refusals[key] = (fp, code, content)
                self._persist({"t": "refusal", "key": key, "fp": fp, "code": code, "content": content})


class Arbiter:
    """Decides every transition of the slots of a catalog.

    It keeps a view of the register in memory and writes each decision through
    the register's fence. If the register refuses a record, another instance has
    taken over: this one marks itself stale and stops (see `_write`).
    """

    PROCESSING_ALLOWANCE = 60  # seconds this arbiter may take to process a request (rule 20)

    def __init__(self, register, catalog, hold_ttl=420, clock=None,
                 request_window=900, retention=30 * 86400):
        if retention < max(86400, request_window + self.PROCESSING_ALLOWANCE):
            raise ValueError("The retention period must cover the request window plus processing, "
                             "and at least 24 hours (rule 20).")
        self.reg = register
        self.catalog = catalog  # {service_id: {"type": ..., "slots": {slot_id: capacity}}}
        self.hold_ttl = hold_ttl
        # This arbiter never discards an outcome, so it keeps them for longer than it declares.
        self.request_window, self.retention = request_window, retention
        self.clock = clock or time.time
        self.lock = threading.RLock()
        self.stale = False
        self.epoch = register.grant()
        # Rule 8 with a single store: rebuild the view by reading the whole log.
        self.res, self.holds, self.bookings, self.chains = {}, {}, {}, {}
        self.ops, self.refused = {}, register.refusals
        records = [(r["n"], k, r) for k, log in register.read().items() for r in log]
        for _, key, rec in sorted(records, key=lambda x: x[0]):
            self._apply(key, rec)
        with register._lock:  # the annotations too are rebuilt from what is persisted
            self.notes = {op: list(notes) for op, notes in register.annotations.items()}
        self._recover()

    # ----- the register view -------------------------------------------------

    def _state(self, key):
        return self.res.get(key, ("free", None, 0))

    def _write(self, key, to, op, **meta):
        """Write one transition through the fence, then update the view."""
        if self.stale:
            raise Stale()
        state, from_op, seq = self._state(key)
        rec = {"epoch": self.epoch, "seq": seq + 1, "from": state, "from_op": from_op,
               "to": to, "op": op if to != "free" else None,
               "at": _iso(self.clock()), "meta": meta}
        try:
            rec = self.reg.append(key, rec)
        except Fenced:
            self.stale = True
            raise Stale() from None
        self._apply(key, rec)
        return rec

    def _apply(self, key, rec):
        """Update the view from one accepted record. Also used to replay the log."""
        self.res[key] = (rec["to"], rec["op"], rec["seq"])
        m, kind = rec["meta"], rec["meta"].get("kind")
        if kind == "hold":
            h = self.holds.setdefault(m["hold_id"], {
                "id": m["hold_id"], "slot_id": m["slot_id"], "service_id": m["service_id"],
                "spots": m["spots"], "expires": m["expires"], "status": "active",
                "op": rec["op"], "units": []})
            h["units"].append(key)
            self.ops[rec["op"]] = ("hold", m["fp"], m["hold_id"])
        elif kind in ("released", "expired", "surplus"):
            h = self.holds[m["hold_id"]]
            h["units"].remove(key)
            if kind != "surplus":
                h["status"] = kind
        elif kind in ("book", "move"):
            h = self.holds[m["hold_id"]]
            h["units"].remove(key)
            h["status"], h["booking_id"] = "converted", m["booking_id"]
            b = self.bookings.setdefault(m["booking_id"], {
                "id": m["booking_id"], "service_id": h["service_id"], "slot_id": h["slot_id"],
                "status": "confirmed", "party_size": m["party_size"], "created": rec["at"],
                "updated": rec["at"], "units": [], "leaving": [], "ops": [], "hold_id": h["id"]})
            if kind == "move" and b["slot_id"] != h["slot_id"]:
                # The move is decided by this record. The units it leaves are
                # cancelled next; a successor finishes the job (see _recover).
                b["leaving"], b["units"], b["slot_id"] = list(b["units"]), [], h["slot_id"]
                self.ops[m["ikey"]] = ("reschedule", m["fp"], b["id"])
            b["units"].append(key)
            b["updated"] = rec["at"]
            if rec["op"] not in b["ops"]:
                b["ops"].append(rec["op"])
            if m.get("ikey"):
                self.ops.setdefault(m["ikey"], ("booking", m["fp"], b["id"]))
        elif kind == "moved":
            self.bookings[m["booking_id"]]["leaving"].remove(key)
        elif kind == "cancel":
            b = self.bookings[m["booking_id"]]
            b["status"], b["updated"] = "canceled", rec["at"]
            b["cancellation"] = {"reason": m.get("reason"), "canceled_by": m.get("by", "buyer"),
                                 "canceled_at": rec["at"]}
            if m.get("ikey"):
                self.ops[m["ikey"]] = ("cancel", m["fp"], b["id"])
        elif kind == "chain":
            self.chains[m["chain_id"]] = {
                "id": m["chain_id"], "decision": "none", "deadline": m["deadline"],
                "items": m["items"], "op": rec["op"], "units": []}
            self.ops[rec["op"]] = ("chain", m["fp"], m["chain_id"])
        elif kind == "decision":
            self.chains[m["chain_id"]]["decision"] = rec["to"]
        elif kind == "prepare":
            self.chains[m["chain_id"]]["units"].append(key)

    def _recover(self):
        """Finish, on taking over, what the log shows was already decided.

        Nothing here decides anything new. A conversion, a cancellation, a move
        or a chain decision that reached the register is carried to the end.
        """
        with self.lock:
            for h in list(self.holds.values()):
                if h["status"] == "converted" and h["units"]:
                    b = self.bookings[h["booking_id"]]
                    self._finish_conversion(h, b["id"], b["party_size"], "book", done=len(b["units"]))
            for b in list(self.bookings.values()):
                for key in list(b["leaving"]):
                    self._write(key, "cancelled", self._state(key)[1], kind="moved", booking_id=b["id"])
                if b["status"] == "canceled":
                    for key in b["units"]:
                        if self._state(key)[0] == "committed":
                            self._write(key, "cancelled", self._state(key)[1], kind="cancel",
                                        booking_id=b["id"], reason=b["cancellation"]["reason"],
                                        by=b["cancellation"]["canceled_by"])
            for c in self.chains.values():
                self._apply_decision(c)

    # ----- catalog and time --------------------------------------------------

    def _units(self, service_id, slot_id):
        service = self.catalog.get(service_id)
        if not service or slot_id not in service["slots"]:
            raise Invalid("validation_error", "Unknown service or slot.")
        return [f"{service_id}/{slot_id}#{i}" for i in range(1, service["slots"][slot_id] + 1)]

    def _expire(self, units):
        """Expiry: held -> free, written when the arbiter next looks at the unit."""
        now = self.clock()
        for key in units:
            state, op, _ = self._state(key)
            if state == "held":
                h = next(h for h in self.holds.values() if key in h["units"])
                if h["expires"] <= now:
                    for unit in list(h["units"]):
                        self._write(unit, "free", None, kind="expired", hold_id=h["id"])

    def _free(self, units):
        return [k for k in units if self._state(k)[0] in AVAILABLE]

    def _replay(self, key, kind, fp):
        """Rule 3: the same identifier returns the same outcome, with no new record."""
        if key in self.ops:
            known_kind, known_fp, ref = self.ops[key]
            if (known_kind, known_fp) != (kind, fp):
                raise Invalid("idempotency_conflict",
                              "This operation identifier was used with other parameters.", 409)
            return ref
        if key in self.refused:
            known_fp, code, content = self.refused[key]
            if known_fp != fp:
                raise Invalid("idempotency_conflict",
                              "This operation identifier was used with other parameters.", 409)
            raise Refused(code, content)
        return None

    def _refuse(self, key, fp, code, content):
        if key:
            self.reg.keep_refusal(key, fp, code, content)
        raise Refused(code, content)

    def _deadline(self, key, fp, not_after):
        """Rule 19: a request is not granted after its deadline.

        Called only when nothing is recorded for the identifier yet: a repeat of
        a request that was granted returns its outcome whatever its deadline.
        """
        if not not_after:
            return
        deadline, now = _parse_time(not_after), self.clock()
        if deadline - now > self.request_window:
            raise Invalid("validation_error", "OAP-Not-After is further ahead than the request window.")
        if now > deadline:
            self._refuse(key, fp, "deadline_passed", "The request arrived after its OAP-Not-After time.")

    # ----- holds ---------------------------------------------------------------

    def availability(self, service_id):
        with self.lock:
            service = self.catalog.get(service_id)
            if not service:
                raise Invalid("validation_error", "Unknown service.")
            slots = []
            for slot_id in service["slots"]:
                units = self._units(service_id, slot_id)
                if not self.stale:
                    self._expire(units)
                states = [self._state(k)[0] for k in units]
                slots.append({"id": slot_id, "service_id": service_id, "capacity": {
                    "total": len(units), "remaining": len(self._free(units)),
                    "held": states.count("held") + states.count("prepared")}})
            return slots

    def hold(self, service_id, slot_id, spots, key, not_after=None):
        if not key:
            raise Invalid("validation_error", "This profile requires Idempotency-Key on hold requests.")
        fp = fingerprint(["hold", service_id, slot_id, spots])
        with self.lock:
            ref = self._replay(key, "hold", fp)
            if ref:
                h = self.holds[ref]
                if h["status"] == "active":  # a repeat after expiry returns `expired` (rule 15)
                    self._expire(list(h["units"]))
                return h
            self._deadline(key, fp, not_after)
            units = self._units(service_id, slot_id)
            self._expire(units)
            free = self._free(units)
            if len(free) < spots:
                self._refuse(key, fp, "slot_unavailable", "The requested slot is no longer available.")
            hold_id = "hold_" + _digest(key)
            expires = self.clock() + self.hold_ttl
            for unit in free[:spots]:
                self._write(unit, "held", key, kind="hold", hold_id=hold_id, slot_id=slot_id,
                            service_id=service_id, spots=spots, expires=expires, fp=fp)
            return self.holds[hold_id]

    def get_hold(self, hold_id):
        h = self.holds.get(hold_id)
        if not h:
            raise Invalid("not_found", "Unknown hold.", 404)
        return h

    def release(self, hold_id):
        with self.lock:
            h = self.get_hold(hold_id)
            if h["status"] == "active":
                self._expire(list(h["units"]))
            if h["status"] == "active":
                for unit in list(h["units"]):
                    self._write(unit, "free", None, kind="released", hold_id=hold_id)
            return h

    # ----- bookings ------------------------------------------------------------

    def _finish_conversion(self, h, booking_id, party_size, kind, done=0, **meta):
        """Confirm the units of a hold up to the party size and free the rest.

        The first confirm record decides the conversion. If this instance is
        replaced before the last one, its successor finishes it (see _recover).
        """
        while h["units"]:
            unit = h["units"][0]
            if done < party_size:
                self._write(unit, "committed", h["op"], kind=kind, hold_id=h["id"],
                            booking_id=booking_id, party_size=party_size, **meta)
                done += 1
            else:
                self._write(unit, "free", None, kind="surplus", hold_id=h["id"])

    def _convertible(self, hold_id, service_id, slot_id, party_size):
        """USP 4.2.1, failure matrix. Returns the hold if it can be converted."""
        h = self.holds.get(hold_id)
        if not h or (h["service_id"], h["slot_id"]) != (service_id, slot_id):
            raise Invalid("validation_error", "Unknown hold for this service and slot.")
        if h["status"] == "active":
            self._expire(list(h["units"]))
        if h["status"] in ("expired", "released"):
            bookable = len(self._free(self._units(service_id, slot_id))) >= party_size
            raise Refused("hold_expired" if bookable else "slot_unavailable",
                          "The hold is no longer active.")
        if h["status"] == "active" and party_size > h["spots"]:
            raise Refused("capacity_exceeded", "The party is larger than the hold.")
        return h

    def book(self, service_id, slot_id, hold_id=None, party_size=1, key=None, not_after=None):
        fp = fingerprint(["booking", service_id, slot_id, hold_id, party_size])
        with self.lock:
            if not hold_id:
                if not key:
                    raise Invalid("validation_error",
                                  "This profile requires Idempotency-Key on bookings made without a hold.")
                ref = self._replay(key, "booking", fp)
                if ref:
                    return self.bookings[ref]
                self._deadline(key, fp, not_after)
                try:  # hold and confirm, written as two records
                    hold_id = self.hold(service_id, slot_id, party_size, "hold:" + key)["id"]
                except Refused as r:
                    self._refuse(key, fp, r.code, r.content)
            h = self._convertible(hold_id, service_id, slot_id, party_size)
            if h["status"] == "converted":  # replay: the existing booking
                return self.bookings[h["booking_id"]]
            booking_id = "bkg_" + _digest(h["op"])
            self._finish_conversion(h, booking_id, party_size, "book", ikey=key, fp=fp)
            return self.bookings[booking_id]

    def get_booking(self, booking_id):
        b = self.bookings.get(booking_id)
        if not b:
            raise Invalid("not_found", "Unknown booking.", 404)
        return b

    def cancel(self, booking_id, key=None, reason=None, by="buyer"):
        fp = fingerprint(["cancel", booking_id])
        with self.lock:
            b = self.get_booking(booking_id)
            if key and self._replay(key, "cancel", fp):
                return b
            if b["status"] == "canceled":
                raise Refused("invalid_transition", "The booking is already canceled.")
            for unit in list(b["units"]):
                self._write(unit, "cancelled", self._state(unit)[1], kind="cancel",
                            booking_id=booking_id, reason=reason, by=by, ikey=key, fp=fp)
            return b

    def reschedule(self, booking_id, slot_id, hold_id=None, key=None, not_after=None):
        """Move a booking. Profile, Section 2.6: confirm the new slot, then cancel the old."""
        fp = fingerprint(["reschedule", booking_id, slot_id, hold_id])
        with self.lock:
            b = self.get_booking(booking_id)
            if not key:
                raise Invalid("validation_error", "This profile requires Idempotency-Key on reschedules.")
            if self._replay(key, "reschedule", fp):
                return b
            if b["status"] != "confirmed":
                raise Refused("invalid_transition", "The booking cannot be rescheduled.")
            if slot_id == b["slot_id"]:
                raise Invalid("validation_error", "The booking is already on that slot.")
            party = b["party_size"]
            if not hold_id:
                self._deadline(key, fp, not_after)
                try:
                    hold_id = self.hold(b["service_id"], slot_id, party, "hold:" + key)["id"]
                except Refused as r:
                    self._refuse(key, fp, r.code, r.content)
            h = self._convertible(hold_id, b["service_id"], slot_id, party)
            if h["status"] == "converted":
                raise Refused("hold_expired", "The hold was already used.")
            # The first of these records decides the move: from then on the
            # booking is on the new slot, and the old units only wait to be freed.
            self._finish_conversion(h, booking_id, party, "move", ikey=key, fp=fp)
            for unit in list(b["leaving"]):
                self._write(unit, "cancelled", self._state(unit)[1], kind="moved", booking_id=booking_id)
            return b

    # ----- chains --------------------------------------------------------------

    def chain_prepare(self, items, deadline, key, not_after=None):
        if not key:
            raise Invalid("validation_error", "Idempotency-Key is required.")
        fp = fingerprint(["chain", items, deadline])
        with self.lock:
            ref = self._replay(key, "chain", fp)
            if ref:
                return self.chains[ref]
            self._deadline(key, fp, not_after)
            if len(items) < 2:
                raise Invalid("validation_error", "A chain needs at least two items.")
            wanted = []
            for item in items:
                units = self._units(item["service_id"], item["slot_id"])
                self._expire(units)
                wanted.append((self._free(units), item.get("spots", 1)))
            chain_id = "chn_" + _digest(key)
            self._write("chain:" + chain_id, "none", key, kind="chain", chain_id=chain_id,
                        items=items, deadline=deadline, fp=fp)
            c = self.chains[chain_id]
            if any(len(free) < spots for free, spots in wanted):
                self._decide(c, "abort")  # nothing was prepared
                return c
            for free, spots in wanted:  # rule 9
                for unit in free[:spots]:
                    self._write(unit, "prepared", key, kind="prepare", chain_id=chain_id)
            return c

    def get_chain(self, chain_id):
        c = self.chains.get(chain_id)
        if not c:
            raise Invalid("not_found", "Unknown chain.", 404)
        return c

    def _decide(self, c, decision):
        self._write("chain:" + c["id"], decision, c["op"], kind="decision", chain_id=c["id"])  # rule 10
        self._apply_decision(c)

    def _apply_decision(self, c):
        """Rule 13: apply the recorded decision to every unit of the chain."""
        move = {"commit": ("prepared", "committed"), "abort": ("prepared", "free"),
                "cancel": ("committed", "cancelled")}.get(c["decision"])
        for unit in c["units"]:
            state, op, _ = self._state(unit)
            if move and state == move[0] and op == c["op"]:
                self._write(unit, move[1], c["op"], kind="apply", chain_id=c["id"])
            elif c["decision"] == "cancel" and state == "prepared" and op == c["op"]:
                self._write(unit, "committed", c["op"], kind="apply", chain_id=c["id"])
                self._write(unit, "cancelled", c["op"], kind="apply", chain_id=c["id"])

    def chain_decide(self, chain_id, decision):
        with self.lock:
            c = self.get_chain(chain_id)
            if c["decision"] == decision:
                self._apply_decision(c)
                return c
            needed = sum(item.get("spots", 1) for item in c["items"])
            prepared = [u for u in c["units"] if self._state(u)[:2] == ("prepared", c["op"])]
            allowed = {  # rules 10 and 11
                "commit": c["decision"] == "none" and len(prepared) == needed,
                "abort": c["decision"] == "none",
                "cancel": c["decision"] == "commit",
            }[decision]
            if not allowed:
                raise Invalid("decision_refused", f"The chain cannot record '{decision}' now.", 409)
            self._decide(c, decision)
            return c

    def chain_view(self, c):
        states = {u: self._state(u) for u in c["units"]}
        needed = sum(item.get("spots", 1) for item in c["items"])
        committed = [u for u, s in states.items() if s[:2] == ("committed", c["op"])]
        items = []
        for item in c["items"]:
            prefix = f"{item['service_id']}/{item['slot_id']}#"
            mine = [s[0] if s[1] == c["op"] else "free" for u, s in states.items() if u.startswith(prefix)]
            items.append(dict(item, state=mine[0] if mine else "free"))
        return {"id": c["id"], "decision": c["decision"], "deadline": c["deadline"], "items": items,
                "committed": c["decision"] == "commit" and len(committed) == needed}  # rule 14

    # ----- evidence ------------------------------------------------------------

    def allocation(self, ops):
        """The last record written for these operations, as the `allocation` object."""
        last = None
        for key, log in self.reg.read().items():
            for rec in log:
                if not key.startswith("chain:") and (rec["op"] in ops or rec["from_op"] in ops):
                    if not last or rec["n"] > last["n"]:
                        last = rec
        if not last:
            return None
        return {"profile": PROFILE, "operation_id": last["op"] or last["from_op"],
                "epoch": last["epoch"], "seq": last["seq"], "from": last["from"],
                "to": last["to"], "guarantee": "software"}

    def _outcome(self, op_id):
        """The recorded outcome of an operation identifier and the operations its records carry."""
        outcome, ops, refusal = "no_record", [], None
        kind, ref = ("hold", op_id) if op_id in self.holds else self.ops.get(op_id, (None, None, None))[::2]
        if kind == "hold":
            h = self.holds[ref]
            if h["status"] == "converted":
                canceled = self.bookings[h["booking_id"]]["status"] == "canceled"
                outcome = "cancelled" if canceled else "committed"
            elif h["status"] == "active":
                # A hold ends when its time runs out. The expiry record is
                # written later, when the slot is next used: a lookup writes nothing.
                outcome = "expired" if h["expires"] <= self.clock() else "held"
            else:
                outcome = h["status"]
            ops = [h["op"]]
        elif kind in ("booking", "reschedule", "cancel"):
            b = self.bookings[ref]
            outcome, ops = ("cancelled" if b["status"] == "canceled" else "committed"), b["ops"]
        elif kind == "chain":
            c = self.chains[ref]
            outcome = {"none": "prepared", "commit": "committed", "abort": "aborted",
                       "cancel": "cancelled"}[c["decision"]]
            ops = [c["op"]]
        elif op_id in self.refused:
            outcome, refusal = "refused", self.refused[op_id][1]
        return outcome, ops, refusal

    def _current(self):
        """A replaced instance must not answer from its old view, nor annotate.

        It could say "no record" for a hold its successor granted. With a single
        store the lease directory is the register, so this is the read-side fence.
        """
        if self.stale or self.reg.epoch != self.epoch:
            self.stale = True
            raise Stale()

    def lookup(self, op_id):
        """Rules 15 to 18: the recorded outcome of an operation identifier. Writes nothing."""
        with self.lock:
            self._current()
            outcome, ops, refusal = self._outcome(op_id)
            answer = self.evidence(ops) if ops else {"profile": PROFILE, "guarantee": "software", "records": []}
            answer.update(operation_id=op_id, outcome=outcome, retention_seconds=self.retention,
                          annotations=self.annotations(ops))
            if refusal:
                answer["refusal"] = refusal
            return answer

    # ----- annotations ---------------------------------------------------------

    def annotations(self, ops):
        """The annotations of these operations, in the order they were written."""
        return [{"operation_id": op, "aseq": a["aseq"], "kind": a["kind"], "digest": a["digest"],
                 "epoch": a["epoch"], "state": a["state"], "recorded_at": a["at"]}
                for op in ops for a in self.notes.get(op, [])]

    def annotate(self, op_id, body, key):
        """Rules 22 to 26: tie a digest to an operation that was committed.

        No transition is written. The annotation goes to the operation's own
        sequence, through the fence, and is durable before the answer.
        """
        if not key:
            raise Invalid("validation_error", "This profile requires Idempotency-Key on annotations.")
        if not isinstance(body, dict) or set(body) != {"kind", "digest"}:
            # Rule 25: a digest and the name of its scheme, never the content itself.
            raise Invalid("validation_error", "An annotation carries 'kind' and 'digest' and nothing else.")
        kind, digest = body["kind"], body["digest"]
        if not isinstance(kind, str) or not ANNOTATION_KIND.match(kind):
            raise Invalid("validation_error", "'kind' is a short lowercase name and a version, like 'name/1'.")
        if not isinstance(digest, str) or not ANNOTATION_DIGEST.match(digest):
            raise Invalid("validation_error", "'digest' is 'sha256:' and 64 lowercase hexadecimal digits.")
        with self.lock:
            self._current()
            ops = self._outcome(op_id)[1]
            if not ops:
                raise Invalid("not_committed", "No commitment is recorded for this operation.", 409)
            op = ops[-1]  # after a reschedule, the operation the booking is committed to now
            notes = self.notes.setdefault(op, [])
            same_key = next((a for a in notes if a["ikey"] == key), None)
            if same_key and (same_key["kind"], same_key["digest"]) != (kind, digest):
                raise Invalid("idempotency_conflict",
                              "This Idempotency-Key was used for another annotation.", 409)
            # Rule 24: the same key or the same digest does not annotate again.
            if not same_key and not any(a["digest"] == digest for a in notes):
                ann = {"aseq": len(notes) + 1, "kind": kind, "digest": digest, "epoch": self.epoch,
                       "at": _iso(self.clock()), "ikey": key}
                try:
                    notes.append(self.reg.annotate(op, ann, self.clock()))
                except Fenced:
                    self.stale = True
                    raise Stale() from None
                except AnnotationRefused as r:
                    raise Invalid(r.code, r.detail, 409) from None
            return {"profile": PROFILE, "operation_id": op_id, "annotations": self.annotations([op])}

    def evidence(self, ops):
        records = []
        for key, log in self.reg.read().items():
            for rec in log:
                if not key.startswith("chain:") and (rec["op"] in ops or rec["from_op"] in ops):
                    records.append({"resource": key, "epoch": rec["epoch"], "seq": rec["seq"],
                                    "from": rec["from"], "to": rec["to"], "recorded_at": rec["at"],
                                    "n": rec["n"]})
        records.sort(key=lambda r: r.pop("n"))
        return {"profile": PROFILE, "operation_id": ops[0], "guarantee": "software", "records": records}

