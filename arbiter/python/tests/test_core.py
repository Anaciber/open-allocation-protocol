# Copyright 2026 The Open Allocation Protocol Authors
# SPDX-License-Identifier: Apache-2.0
"""Unit tests of the register and the arbiter, including injected faults.

Run from arbiter/python:  python -m unittest discover -s tests -v
"""
import os
import tempfile
import threading
import unittest

from oap_arbiter import Arbiter, Fenced, Invalid, Refused, Register, Stale
from oap_arbiter.core import _iso

CATALOG = {"court": {"type": "appointment", "slots": {"s1": 1, "s2": 1, "s3": 1}},
           "class": {"type": "group", "slots": {"g1": 3}}}


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class DyingRegister(Register):
    """A register whose lease is taken by another instance after `left` more records."""

    left = None

    def append(self, key, rec):
        if self.left is not None:
            if self.left == 0:
                self.left = None
                self.grant()
            else:
                self.left -= 1
        return super().append(key, rec)


def code(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except Refused as r:
        return r.code
    except Invalid as e:
        return e.code
    return None


class RegisterTest(unittest.TestCase):
    def test_fence_checks_epoch_position_and_state(self):
        reg = Register()
        epoch = reg.grant()
        ok = {"epoch": epoch, "seq": 1, "from": "free", "from_op": None, "to": "held", "op": "a"}
        reg.append("r", ok)
        for bad in (dict(ok, seq=2, epoch=epoch - 1, from_op=None),            # old epoch
                    dict(ok, seq=3, **{"from": "held", "from_op": "a"}),      # wrong position
                    dict(ok, seq=2)):                                         # wrong state before
            with self.assertRaises(Fenced):
                reg.append("r", bad)
        self.assertEqual(len(reg.logs["r"]), 1)

    def test_log_survives_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "register.jsonl")
        a = Arbiter(Register(path), CATALOG, clock=Clock())
        h = a.hold("court", "s1", 1, "k1")
        b = a.book("court", "s1", h["id"])
        again = Arbiter(Register(path), CATALOG, clock=Clock())
        self.assertEqual(again.epoch, a.epoch + 1)
        self.assertEqual(again.get_booking(b["id"])["status"], "confirmed")
        self.assertEqual(code(again.hold, "court", "s1", 1, "k2"), "slot_unavailable")
        self.assertEqual(again.hold("court", "s1", 1, "k1")["id"], h["id"])  # rule 3 across restarts


class ArbiterTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.reg = DyingRegister()
        self.a = Arbiter(self.reg, CATALOG, hold_ttl=420, clock=self.clock)

    def successor(self):
        return Arbiter(self.reg, CATALOG, hold_ttl=420, clock=self.clock)

    def states(self, service, slot, arbiter=None):
        arbiter = arbiter or self.a
        return sorted(self.reg.last(u)[0] for u in arbiter._units(service, slot))

    def test_one_hold_per_slot_under_a_race(self):
        results = []

        def attempt(i):
            try:
                results.append(self.a.hold("court", "s1", 1, f"k{i}")["id"])
            except Refused as r:
                results.append(r.code)

        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(40)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("slot_unavailable"), 39)
        self.assertEqual(len(self.reg.logs["court/s1#1"]), 1)

    def test_same_identifier_same_outcome(self):
        h = self.a.hold("court", "s1", 1, "k1")
        self.assertIs(self.a.hold("court", "s1", 1, "k1"), h)
        self.assertEqual(code(self.a.hold, "court", "s2", 1, "k1"), "idempotency_conflict")
        self.assertEqual(code(self.a.hold, "court", "s1", 1, "k2"), "slot_unavailable")
        self.a.release(h["id"])
        self.assertEqual(code(self.a.hold, "court", "s1", 1, "k2"), "slot_unavailable")  # same answer again
        self.assertEqual(self.a.hold("court", "s1", 1, "k1")["status"], "released")      # never holds again
        self.assertEqual(self.a.hold("court", "s1", 1, "k3")["status"], "active")

    def test_expiry_and_failure_matrix(self):
        h = self.a.hold("court", "s1", 1, "k1")
        self.clock.now += 421
        self.assertEqual(code(self.a.book, "court", "s1", h["id"]), "hold_expired")
        self.assertEqual(h["status"], "expired")
        other = self.a.hold("court", "s1", 1, "k2")
        self.assertEqual(code(self.a.book, "court", "s1", h["id"]), "slot_unavailable")
        self.assertEqual(code(self.a.book, "court", "s1", "hold_nope"), "validation_error")
        b = self.a.book("court", "s1", other["id"])
        self.assertIs(self.a.book("court", "s1", other["id"]), b)  # replay returns the booking

    def test_capacity_units_and_surplus(self):
        h = self.a.hold("class", "g1", 3, "k1")
        self.assertEqual(code(self.a.hold, "class", "g1", 1, "k2"), "slot_unavailable")
        self.assertEqual(code(self.a.book, "class", "g1", h["id"], 4), "capacity_exceeded")
        b = self.a.book("class", "g1", h["id"], 2)
        self.assertEqual(self.states("class", "g1"), ["committed", "committed", "free"])
        self.a.cancel(b["id"])
        self.assertEqual(self.states("class", "g1"), ["cancelled", "cancelled", "free"])
        self.assertEqual(code(self.a.cancel, b["id"]), "invalid_transition")
        self.assertEqual(self.a.hold("class", "g1", 3, "k3")["status"], "active")

    def test_booking_without_hold_needs_an_identifier(self):
        self.assertEqual(code(self.a.book, "court", "s1"), "validation_error")
        b = self.a.book("court", "s1", key="k1")
        self.assertIs(self.a.book("court", "s1", key="k1"), b)
        self.assertEqual([r["to"] for r in self.reg.logs["court/s1#1"]], ["held", "committed"])
        self.assertEqual(code(self.a.book, "court", "s1", key="k2"), "slot_unavailable")

    def test_reschedule_moves_or_leaves_untouched(self):
        b = self.a.book("court", "s1", key="k1")
        self.a.hold("court", "s2", 1, "blocker")
        self.assertEqual(code(self.a.reschedule, b["id"], "s2", key="m1"), "slot_unavailable")
        self.assertEqual((b["slot_id"], self.states("court", "s1")), ("s1", ["committed"]))
        self.a.reschedule(b["id"], "s3", key="m2")
        self.assertEqual((b["slot_id"], b["leaving"]), ("s3", []))
        self.assertEqual((self.states("court", "s1"), self.states("court", "s3")), (["cancelled"], ["committed"]))
        self.assertEqual(self.a.hold("court", "s1", 1, "k9")["status"], "active")
        self.a.cancel(b["id"])
        self.assertEqual(self.states("court", "s3"), ["cancelled"])

    def test_chain_all_or_nothing(self):
        items = [{"service_id": "court", "slot_id": "s1"}, {"service_id": "class", "slot_id": "g1", "spots": 2}]
        self.a.hold("court", "s1", 1, "blocker")
        c = self.a.chain_prepare(items, "2027-01-01T00:00:00Z", "c1")
        self.assertEqual((c["decision"], self.states("class", "g1")), ("abort", ["free"] * 3))
        self.a.release("hold_" + __import__("oap_arbiter.core", fromlist=["_digest"])._digest("blocker"))
        c = self.a.chain_prepare(items, "2027-01-01T00:00:00Z", "c2")
        self.assertEqual(self.states("court", "s1"), ["prepared"])
        self.clock.now += 10_000  # rule 12: prepared does not expire on its own
        self.assertEqual(code(self.a.hold, "court", "s1", 1, "k5"), "slot_unavailable")
        view = self.a.chain_view(self.a.chain_decide(c["id"], "commit"))
        self.assertTrue(view["committed"])
        self.assertEqual(code(self.a.chain_decide, c["id"], "abort"), "decision_refused")  # rule 11
        self.a.chain_decide(c["id"], "cancel")
        self.assertEqual(self.states("court", "s1") + self.states("class", "g1"),
                         ["cancelled", "cancelled", "cancelled", "free"])

    def test_chain_abort_releases(self):
        items = [{"service_id": "court", "slot_id": "s1"}, {"service_id": "court", "slot_id": "s2"}]
        c = self.a.chain_prepare(items, "2027-01-01T00:00:00Z", "c1")
        self.a.chain_decide(c["id"], "abort")
        self.assertEqual(self.states("court", "s1") + self.states("court", "s2"), ["free", "free"])
        self.assertEqual(code(self.a.chain_decide, c["id"], "commit"), "decision_refused")

    # ----- faults ------------------------------------------------------------

    def test_replaced_instance_is_fenced(self):
        old = self.a
        held = old.hold("court", "s2", 1, "before")
        new = self.successor()
        new.hold("court", "s1", 1, "n1")
        with self.assertRaises(Stale):
            old.hold("court", "s1", 1, "o1")          # would be a second hold on s1
        with self.assertRaises(Stale):
            old.book("court", "s2", held["id"])       # a late confirm
        self.assertEqual(len(self.reg.logs["court/s1#1"]), 1)
        self.assertEqual(new.book("court", "s2", held["id"])["status"], "confirmed")

    def test_without_the_fence_the_slot_is_allocated_twice(self):
        reg = Register(fence=False)
        old = Arbiter(reg, CATALOG, clock=self.clock)
        new = Arbiter(reg, CATALOG, clock=self.clock)
        first = new.book("court", "s1", key="n1")
        second = old.book("court", "s1", key="o1")
        self.assertEqual((first["status"], second["status"]), ("confirmed", "confirmed"))

    def test_successor_finishes_a_conversion(self):
        h = self.a.hold("class", "g1", 3, "k1")
        self.reg.left = 1  # the lease is lost after the first confirm record
        with self.assertRaises(Stale):
            self.a.book("class", "g1", h["id"], 2)
        new = self.successor()
        self.assertEqual(self.states("class", "g1"), ["committed", "committed", "free"])
        self.assertEqual(new.get_booking(new.holds[h["id"]]["booking_id"])["status"], "confirmed")

    def test_successor_finishes_a_move(self):
        b = self.a.book("court", "s1", key="k1")
        h = self.a.hold("court", "s2", 1, "k2")
        self.reg.left = 1  # lost between confirming the new slot and freeing the old one
        with self.assertRaises(Stale):
            self.a.reschedule(b["id"], "s2", hold_id=h["id"], key="m1")
        self.assertEqual(self.states("court", "s1") + self.states("court", "s2"), ["committed", "committed"])
        new = self.successor()
        moved = new.get_booking(b["id"])
        self.assertEqual((moved["slot_id"], moved["leaving"]), ("s2", []))
        self.assertEqual(self.states("court", "s1"), ["cancelled"])
        self.assertIs(new.reschedule(b["id"], "s2", hold_id=h["id"], key="m1"), moved)

    def test_successor_applies_a_chain_decision(self):
        items = [{"service_id": "court", "slot_id": "s1"}, {"service_id": "court", "slot_id": "s2"}]
        c = self.a.chain_prepare(items, "2027-01-01T00:00:00Z", "c1")
        self.reg.left = 2  # the decision and one unit are written, then the lease is lost
        with self.assertRaises(Stale):
            self.a.chain_decide(c["id"], "commit")
        self.assertFalse(self.a.chain_view(self.a.chains[c["id"]])["committed"])  # rule 14
        new = self.successor()
        self.assertTrue(new.chain_view(new.get_chain(c["id"]))["committed"])

    def test_evidence_is_a_legal_path(self):
        b = self.a.book("court", "s1", key="k1")
        self.a.cancel(b["id"])
        records = self.a.evidence(b["ops"])["records"]
        self.assertEqual([(r["from"], r["to"]) for r in records],
                         [("free", "held"), ("held", "committed"), ("committed", "cancelled")])
        self.assertEqual([r["seq"] for r in records], [1, 2, 3])


class UnknownOutcomeTest(unittest.TestCase):
    """Rules 15 to 21: lookups, request deadlines and retention."""

    def setUp(self):
        self.clock = Clock()
        self.reg = Register()
        self.a = Arbiter(self.reg, CATALOG, hold_ttl=420, clock=self.clock)

    def at(self, seconds):
        return _iso(self.clock.now + seconds)

    def test_lookup_answers_a_lost_response(self):
        h = self.a.hold("court", "s1", 1, "k1")  # the agent never saw this answer
        found = self.a.lookup("k1")
        self.assertEqual(found["outcome"], "held")
        self.assertEqual([(r["from"], r["to"]) for r in found["records"]], [("free", "held")])
        self.assertEqual(self.a.lookup(h["id"])["outcome"], "held")
        b = self.a.book("court", "s1", h["id"])
        self.assertEqual(self.a.lookup("k1")["outcome"], "committed")
        self.a.cancel(b["id"], key="c1")
        self.assertEqual(self.a.lookup("k1")["outcome"], "cancelled")
        self.assertEqual(self.a.lookup("c1")["outcome"], "cancelled")

    def test_empty_lookup_is_no_record(self):
        found = self.a.lookup("never-sent")
        self.assertEqual((found["outcome"], found["records"]), ("no_record", []))
        self.assertEqual(found["retention_seconds"], 30 * 86400)

    def test_lookup_writes_nothing(self):
        self.a.hold("court", "s1", 1, "k1")
        self.clock.now += 421
        before = self.reg.read()
        self.assertEqual(self.a.lookup("k1")["outcome"], "expired")
        self.assertEqual(self.reg.read(), before)

    def test_retry_after_expiry_returns_expired(self):
        self.a.hold("court", "s1", 1, "k1")
        self.clock.now += 421
        self.assertEqual(self.a.hold("court", "s1", 1, "k1")["status"], "expired")
        self.assertEqual(self.a.hold("court", "s1", 1, "k2")["status"], "active")  # a new identifier

    def test_a_late_request_is_refused_and_the_refusal_kept(self):
        self.assertEqual(code(self.a.hold, "court", "s1", 1, "k1", self.at(-1)), "deadline_passed")
        self.assertEqual(code(self.a.hold, "court", "s1", 1, "k1"), "deadline_passed")  # no deadline now
        found = self.a.lookup("k1")
        self.assertEqual((found["outcome"], found["refusal"]), ("refused", "deadline_passed"))
        self.assertNotIn("court/s1#1", self.reg.logs)  # nothing was held
        self.assertEqual(code(self.a.book, "court", "s2", key="b1", not_after=self.at(-1)), "deadline_passed")

    def test_a_granted_request_ignores_its_deadline_on_retry(self):
        h = self.a.hold("court", "s1", 1, "k1", self.at(60))
        self.clock.now += 120
        self.assertIs(self.a.hold("court", "s1", 1, "k1", self.at(-60)), h)

    def test_a_deadline_beyond_the_window_is_rejected_and_not_kept(self):
        self.assertEqual(code(self.a.hold, "court", "s1", 1, "k1", self.at(901)), "validation_error")
        self.assertEqual(code(self.a.hold, "court", "s1", 1, "k1", "tomorrow"), "validation_error")
        self.assertEqual(self.a.lookup("k1")["outcome"], "no_record")
        self.assertEqual(self.a.hold("court", "s1", 1, "k1", self.at(900))["status"], "active")

    def test_refusals_survive_a_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "register.jsonl")
        a = Arbiter(Register(path), CATALOG, clock=self.clock)
        self.assertEqual(code(a.hold, "court", "s1", 1, "k1", self.at(-1)), "deadline_passed")
        again = Arbiter(Register(path), CATALOG, clock=self.clock)
        self.assertEqual(code(again.hold, "court", "s1", 1, "k1"), "deadline_passed")
        self.assertEqual(again.lookup("k1")["outcome"], "refused")

    def test_a_replaced_instance_does_not_answer_lookups(self):
        self.a.hold("court", "s1", 1, "k1")
        new = Arbiter(self.reg, CATALOG, hold_ttl=420, clock=self.clock)
        new.hold("court", "s2", 1, "k2")
        with self.assertRaises(Stale):
            self.a.lookup("k2")  # its view has no k2: it must not say "no record"
        self.assertEqual(new.lookup("k1")["outcome"], "held")

    def test_chain_outcomes(self):
        items = [{"service_id": "court", "slot_id": "s1"}, {"service_id": "court", "slot_id": "s2"}]
        c = self.a.chain_prepare(items, "2027-01-01T00:00:00Z", "c1")
        self.assertEqual(self.a.lookup("c1")["outcome"], "prepared")
        self.a.chain_decide(c["id"], "commit")
        self.assertEqual(self.a.lookup("c1")["outcome"], "committed")

    def test_retention_must_cover_the_window(self):
        with self.assertRaises(ValueError):
            Arbiter(Register(), CATALOG, request_window=900, retention=3600)
        with self.assertRaises(ValueError):
            Arbiter(Register(), CATALOG, request_window=200000, retention=200030)


D1, D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
NOTE = {"kind": "example-evidence/1", "digest": D1}


class AnnotateTest(unittest.TestCase):
    """Rules 22 to 26: annotations of an operation that was committed."""

    def setUp(self):
        self.clock = Clock()
        self.reg = Register(annotate_window=3600)
        self.a = Arbiter(self.reg, CATALOG, clock=self.clock)

    def committed(self, slot="s1", key="k1"):
        return self.a.book("court", slot, self.a.hold("court", slot, 1, key)["id"])

    def test_an_annotation_is_kept_and_no_resource_changes(self):
        self.committed()
        before = self.reg.read()
        notes = self.a.annotate("k1", NOTE, "n1")["annotations"]
        self.assertEqual([(n["aseq"], n["digest"], n["epoch"], n["state"]) for n in notes],
                         [(1, D1, self.a.epoch, "committed")])
        self.assertEqual(self.reg.read(), before)  # no record, no new seq
        self.assertEqual(self.a.lookup("k1")["annotations"], notes)
        self.assertEqual(self.a.lookup("k1")["outcome"], "committed")

    def test_the_same_key_or_the_same_digest_annotates_once(self):
        self.committed()
        self.a.annotate("k1", NOTE, "n1")
        self.a.annotate("k1", NOTE, "n1")                     # same key
        self.a.annotate("k1", NOTE, "n2")                     # same digest, other key
        notes = self.a.annotate("k1", {"kind": "example-evidence/1", "digest": D2}, "n3")["annotations"]
        self.assertEqual([(n["aseq"], n["digest"]) for n in notes], [(1, D1), (2, D2)])
        self.assertEqual(code(self.a.annotate, "k1", {"kind": "example-evidence/1", "digest": D2}, "n1"),
                         "idempotency_conflict")

    def test_only_what_was_committed_takes_annotations(self):
        self.a.hold("court", "s1", 1, "k1")
        self.assertEqual(code(self.a.annotate, "k1", NOTE, "n1"), "not_committed")      # held
        self.assertEqual(code(self.a.annotate, "nobody", NOTE, "n1"), "not_committed")  # no record
        self.a.release(self.a.hold("court", "s1", 1, "k1")["id"])
        self.assertEqual(code(self.a.annotate, "k1", NOTE, "n1"), "not_committed")      # released
        self.assertEqual(self.reg.annotations, {})

    def test_a_cancelled_operation_takes_annotations_only_within_the_window(self):
        b = self.committed()
        self.a.cancel(b["id"])
        self.clock.now += 3600
        notes = self.a.annotate("k1", NOTE, "n1")["annotations"]
        self.assertEqual(notes[0]["state"], "cancelled")
        self.clock.now += 1
        self.assertEqual(code(self.a.annotate, "k1", {"kind": "example-evidence/1", "digest": D2}, "n2"),
                         "annotation_window_closed")
        self.assertEqual(len(self.a.lookup("k1")["annotations"]), 1)

    def test_the_window_is_a_parameter_of_the_register(self):
        reg = Register(annotate_window=10)
        a = Arbiter(reg, CATALOG, clock=self.clock)
        b = a.book("court", "s1", a.hold("court", "s1", 1, "k1")["id"])
        a.cancel(b["id"])
        self.clock.now += 11
        self.assertEqual(code(a.annotate, "k1", NOTE, "n1"), "annotation_window_closed")

    def test_an_annotation_carries_a_digest_and_nothing_else(self):
        self.committed()
        for bad in ({"kind": "example-evidence/1", "digest": D1, "text": "the answer"},
                    {"kind": "example-evidence/1"},
                    {"kind": "Example Evidence", "digest": D1},
                    {"kind": "example-evidence/1", "digest": "sha256:abc"},
                    {"kind": "example-evidence/1", "digest": "the answer itself"}):
            self.assertEqual(code(self.a.annotate, "k1", bad, "n1"), "validation_error")
        self.assertEqual(code(self.a.annotate, "k1", NOTE, None), "validation_error")
        self.assertEqual(self.reg.annotations, {})

    def test_a_replaced_instance_does_not_annotate(self):
        self.committed()
        new = Arbiter(self.reg, CATALOG, clock=self.clock)
        with self.assertRaises(Stale):
            self.a.annotate("k1", NOTE, "n1")
        self.assertEqual(self.reg.annotations, {})
        self.assertEqual(new.annotate("k1", NOTE, "n1")["annotations"][0]["epoch"], new.epoch)

    def test_the_register_fences_annotations_by_epoch_and_position(self):
        self.committed()
        op = self.a.lookup("k1")["records"] and self.a._outcome("k1")[1][-1]
        note = {"aseq": 1, "kind": "example-evidence/1", "digest": D1, "epoch": self.a.epoch,
                "at": _iso(self.clock()), "ikey": "n1"}
        for bad in (dict(note, epoch=self.a.epoch - 1), dict(note, aseq=2)):
            with self.assertRaises(Fenced):
                self.reg.annotate(op, bad, self.clock())
        self.reg.annotate(op, note, self.clock())
        with self.assertRaises(Fenced):
            self.reg.annotate(op, dict(note, digest=D2), self.clock())  # position 1 is taken

    def test_annotations_survive_a_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "register.jsonl")
        a = Arbiter(Register(path), CATALOG, clock=self.clock)
        b = a.book("court", "s1", a.hold("court", "s1", 1, "k1")["id"])
        a.annotate("k1", NOTE, "n1")
        a.cancel(b["id"])
        again = Arbiter(Register(path), CATALOG, clock=self.clock)
        self.assertEqual([n["digest"] for n in again.lookup("k1")["annotations"]], [D1])
        again.annotate("k1", NOTE, "n9")  # the same digest, after the restart
        notes = again.annotate("k1", {"kind": "example-evidence/1", "digest": D2}, "n2")["annotations"]
        self.assertEqual([(n["aseq"], n["state"]) for n in notes], [(1, "committed"), (2, "cancelled")])
        self.clock.now += 3601  # the cancellation time is rebuilt from the log too
        third = {"kind": "example-evidence/1", "digest": "sha256:" + "3" * 64}
        self.assertEqual(code(again.annotate, "k1", third, "n3"), "annotation_window_closed")

    def test_a_chain_takes_annotations_once_committed(self):
        c = self.a.chain_prepare([{"service_id": "court", "slot_id": "s1"},
                                  {"service_id": "court", "slot_id": "s2"}], None, "c1")
        self.assertEqual(code(self.a.annotate, "c1", NOTE, "n1"), "not_committed")  # prepared
        self.a.chain_decide(c["id"], "commit")
        self.assertEqual(len(self.a.annotate("c1", NOTE, "n1")["annotations"]), 1)

    def test_concurrent_annotations_of_one_digest_leave_one(self):
        self.committed()
        threads = [threading.Thread(target=self.a.annotate, args=("k1", NOTE, f"n{i}")) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.reg.annotations[self.a._outcome("k1")[1][-1]]), 1)


if __name__ == "__main__":
    unittest.main()
