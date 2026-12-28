# Conformance

`oap_check.py` drives a running scheduling server and checks that no slot is allocated twice: under a race, under retries, and when the instance in charge is replaced.

It speaks the REST binding of the Universal Scheduling Protocol (USP), so its first group of checks runs against **any USP business that supports holds**, whether or not it has heard of OAP.

```
python conformance/oap_check.py --base-url https://test.business.example \
       --service-id svc_court_001 --slots slot_a,slot_b,slot_c
```

**If your system has its own API, not USP,** write an adapter of about fifty lines and pass it with `--adapter`: start from [`adapters/template.py`](adapters/template.py). Results anyone has reported are in [RESULTS.md](RESULTS.md); add yours with the *Checker result* issue template.

Python 3.10 or later, standard library only. The checker creates holds and bookings: point it at a test system. Give it free slots of an `appointment`-type service (one unit per slot); a full run uses 32, and checks that lack slots are skipped. `--json report.json` writes the result to a file. The exit code is 0 when nothing failed.

## The checks

| Id | Group | What is checked | Source |
|---|---|---|---|
| U1 | USP | One active hold per slot when 32 agents ask at once | USP 4.2 · OAP rule 1 |
| U2 | USP | A repeated hold request returns the first hold | USP 9.1.1 · OAP rule 3 |
| U3 | USP | The same key with other parameters is rejected with 409 | USP 9.1.1 |
| U4 | USP | A released slot can be held again, and release can be repeated | USP 4.3.3 |
| U5 | USP | One booking per hold when the confirm is retried 16 times at once | USP 4.2.1 · OAP rule 3 |
| U6 | USP | A booking without a hold cannot take a held slot | USP 5.3.1 |
| U7 | USP | Cancelling a booking frees its slot | USP 5.3.5 |
| U8 | USP | Reschedule moves the booking, or leaves it where it was | USP 5.3.6 |
| U9 | USP | A lapsed hold frees the slot and cannot be converted | USP 4.2.1 |
| P1 | Profile | An operation identifier never holds twice, even after release | OAP rule 3 |
| P2 | Profile | Responses carry the record that decided them (`allocation`) | Profile 4 |
| P3 | Profile | Evidence is a legal, gapless path of records; its signature verifies | Profile 7.1 |
| P4 | Profile | A chain commits every slot or none; prepared slots do not lapse; a commit is not turned into an abort | OAP rules 9 to 14 |
| P5 | Profile | A hold whose response was lost can be looked up; an identifier never sent is `no_record`; a lookup writes nothing | OAP rules 16 and 18 |
| P6 | Profile | A request after its `OAP-Not-After` time is refused with `deadline_passed`, and a retry does not change that | OAP rule 19 |
| P7 | Profile | A retry after a hold lapsed returns `expired`, never a new active hold | OAP rules 3 and 15 |
| P8 | Profile | A digest sent nine times is annotated once; a second digest takes position 2; no record and no outcome changes; the lookup returns the annotations; a key reused for another digest gets 409 | OAP rules 22 and 24 to 26 |
| P9 | Profile | A hold never confirmed and an identifier never sent take no annotations; a body that is not exactly a kind and a digest is refused | OAP rules 23 and 25 |
| F1 | Faults | A replaced instance cannot hold a slot | OAP rule 1 |
| F2 | Faults | A replaced instance cannot confirm late | OAP rule 1 |
| F3 | Faults | What was acknowledged survives a takeover | OAP rule 2 |
| F4 | Faults | Each takeover raises the epoch, and the log goes on from where it was | OAP 1 |
| F5 | Faults | A replaced instance cannot annotate | OAP rule 22 |
| F6 | Faults | A cancelled operation takes annotations within the declared window and not after it | OAP rule 23 |

U9 and P7 need time to pass: use the fault interface, or `--wait-expiry SECONDS` with the server's hold duration. P5 to P7 are skipped for a server that declares a profile older than `oap-usp/0.4`. P8, P9, F5 and F6 are skipped for a profile older than `oap-usp/0.5` and for a server that does not declare annotations, which are optional; if the server asks its connector for a bearer token, pass it with `--connector-token`.

## The fault interface

Races and retries can be provoked from outside. A failover cannot: the server has to cooperate. A server that wants the fault checks exposes three calls **in test builds only**, and the checker is told with `--test-control`.

| Call | Effect |
|---|---|
| `POST /_oap/test/slots` `{service_id, slots: [...], capacity}` | Creates free slots for the run. |
| `POST /_oap/test/clock` `{advance_seconds}` | Moves the server's clock forward. |
| `POST /_oap/test/takeover` → `{epoch}` | A new instance takes charge of every slot. The old instance is kept alive and is not told. |

After a takeover, a request that carries the header `OAP-Test-Instance: previous` is handled by the old instance, as a client that still holds a connection to it would be. A correct server refuses whatever the old instance tries to write. The answer to the client may be any error; the checker looks at what ended up allocated.

These calls must never be reachable in production.

## What a pass means

The checks are written by hand from the rules of the specification and the profile. They are not yet generated from the traces of the TLA+ models, which is the plan in [ROADMAP.md](../ROADMAP.md), and they do not cover a replicated register. A pass is evidence that a server keeps the rules in the cases listed above. It is not a claim of OAP conformance, and nobody should present it as one.

Results against the reference arbiter in this repository, 15 December 2026: 17 passed, 0 failed, 0 skipped. With the arbiter's fence turned off (`--no-fence`), F1 and F2 fail with a double allocation.
