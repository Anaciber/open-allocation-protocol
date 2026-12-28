# Reference arbiter

Two arbiters belong in this repository.

| Arbiter | Folder | State |
|---|---|---|
| Python, single node | [`python/`](python/) | Works. Written to be read next to the specification and to give the checker something to check. |
| Rust, single node and then replicated | not yet | In preparation. See [ROADMAP.md](../ROADMAP.md). |

Both use the **software** guarantee level: the fence is code. See the [USP profile](../spec/profiles/usp/), Section 5, for what that means and for the hardware level.

## The Python arbiter

Under a thousand lines, standard library only. It implements [`OAP-0.4-draft.md`](../spec/OAP-0.4-draft.md) for one store and serves it through the [USP profile](../spec/profiles/usp/).

| File | What it is |
|---|---|
| [`oap_arbiter/core.py`](python/oap_arbiter/core.py) | `Register`: the durable log and the fence (rule 1). `Arbiter`: holds, confirms, cancels, reschedules and chains, each written through the fence; lookups by operation identifier and request deadlines (rules 15 to 21); annotations (rules 22 to 26). |
| [`oap_arbiter/server.py`](python/oap_arbiter/server.py) | The HTTP front: the USP calls the profile maps, the evidence, annotation and chain additions, and the fault interface for the checker. |
| [`oap_arbiter/signing.py`](python/oap_arbiter/signing.py) | HTTP message signatures (RFC 9421, ES256) on evidence responses. Optional; needs the `cryptography` package. |
| [`tests/test_core.py`](python/tests/test_core.py) | Unit tests, including the lease being lost in the middle of a conversion, a move and a chain. |

### Run it

```
cd arbiter/python
python -m oap_arbiter --data register.jsonl --sign
```

Python 3.10 or later. It listens on `http://127.0.0.1:8377` with a small demo catalog (a court with hourly slots and a class with eight places).

```
curl -s -X POST localhost:8377/availability/holds \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: 6f1c2a9e-0001' \
  -d '{"service_id":"svc_court_001","slot_id":"slot_20270115_1000","spots":1}'
```

Send it again with another `Idempotency-Key` and the answer is `slot_unavailable`. Send it again with the same key and the answer is the same hold.

### Test it

```
cd arbiter/python
python -m unittest discover -s tests -v
python -m oap_arbiter --test-control --sign &
python ../../conformance/oap_check.py --base-url http://127.0.0.1:8377 --test-control
```

### See it fail without the fence

```
python -m oap_arbiter --port 8378 --test-control --no-fence &
python ../../conformance/oap_check.py --base-url http://127.0.0.1:8378 --test-control --only F1,F2
```

With the fence off, an instance that has been replaced still writes, and the checker reports a double allocation. It is the same counterexample the model checker finds in `OapRegisterNoFence.cfg`, on running code.

### What it does and does not do

- **Annotations.** `POST /operations/{operation_id}/annotations` ties a digest to an operation that was committed. `--annotate-window SECONDS` sets how long a cancelled operation still takes them (default 3600). `--connector-token TOKEN` makes the route require `Authorization: Bearer TOKEN`; without it, anyone who reaches the arbiter can annotate.
- **One store.** Rules 1 to 3, 9 to 14 and 22 to 26 of the draft. Rules 4 to 8 (replicated register, majority read, repair) need several replicas and are not implemented.
- **The lease directory is the store.** Each start of the arbiter takes a new lease with a higher epoch. Two processes on one file are not supported; in a test, two instances share one register in memory.
- **Durable before it answers.** Every record is written and synced to disk before the response is sent (rule 2). The whole state is rebuilt from the log on start.
- **A successor finishes what was decided.** A conversion, a cancellation, a move or a chain decision that reached the log is carried to the end by the next instance. It decides nothing new.
- **Chains within one arbiter.** The slots of a chain must belong to this arbiter. A coordinator across businesses is not specified yet.
- **Not a full USP business.** No catalog feed, no payments, no webhooks, no request authentication, no MCP binding. Booking details other than the slot are not stored.
- **Signing key.** Generated at each start and published in `/.well-known/usp`. A real deployment would keep a stable key.

It is a reference to read and to test against. Do not put it in front of customers.
