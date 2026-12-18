# Changelog

Weekly status notes live in [`status/`](status/). This file lists notable changes.

## 2026-W51

- Weekly status note for W51 in [`status/2026-W51.md`](status/2026-W51.md) (18 Dec 2026).
- **`oap-check` 0.3.1** (15 Dec 2026): adapters, so a booking system with its own API can be checked without speaking USP (`--adapter`, template and a working example). A public **results board** (`conformance/RESULTS.md`) and an issue template to report a run. `llms.txt` at the root for agents that read the repository.
- **USP profile draft 0.3** (15 Dec 2026). Reschedule and UCP-native mode are mapped; evidence responses can be signed (RFC 9421); the capability is declared under each business's own domain, as USP and UCP ask, with a JSON Schema to serve. The rule for holds of several capacity units is restated: all held or none, under one operation identifier. The commitment semantics stay at draft 0.2.
- **Reference arbiter, single node, in Python** in `arbiter/python/`: the register with its fence, holds, bookings, cancellation, reschedule, chains, evidence and its signature, served through the USP profile. Unit tests include the lease being lost in the middle of an operation.
- **`oap-check`** in `conformance/`: 17 checks against a running server. Nine use only USP and run against any USP business with holds; four need the profile; four need a fault interface and replace the instance in charge.
- **Extended model run**: `OapReplicaWide.cfg` checked to completion with no error (9,505,117 distinct states).
- **Continuous integration**: the model checker on every push (passing configurations and the variants that must fail), the arbiter's tests, and the checker against the arbiter with the fence on and off.
- **Specification draft 0.2** (15 Dec 2026): one vocabulary across the README, the commitment semantics, the USP profile and the models. The semantics draft gains a Vocabulary section; the README's list of operations now matches it.
- Draft 0.1 of the commitment semantics published in `spec/` (15 Dec 2026).
- Draft 0.1 of the OAP profile for the Universal Scheduling Protocol (USP) published in `spec/profiles/usp/`, with an OpenAPI description of its two optional additions (evidence and chained reservations).
- README: software and hardware implementations of the fence.
- TLA+ safety models published in `tla/`: single register, majority-replicated register with cancellation, and chained reservation across owners. Checked with TLC; results and failing variants in `tla/README.md`.

## 2026-W50

- Governance documents, roadmap and thesis published (8 Dec 2026).
- "Try it today" section: Genius Lock in the official MCP Registry and signed usage metrics.
- Weekly status notes started.
