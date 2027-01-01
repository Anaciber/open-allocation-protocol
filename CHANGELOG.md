# Changelog

Weekly status notes live in [`status/`](status/). This file lists notable changes.

## 2026-W53

- Weekly status note [`status/2026-W53.md`](status/2026-W53.md): draft 0.4 and profile 0.5 (annotations), stated limits.
- **Specification draft 0.4** (28 Dec 2026). New Section 5.5, rules 22 to 26: **Annotate**, an operation that ties the digest of an external object to an operation that was committed, without writing a transition. Annotations have their own sequence per operation and pass the fence; they are accepted only on what was committed, and on a cancelled operation only within a declared window (one hour by default); the same key or the same digest annotates once; an annotation carries a digest, never content. Rules 1 to 21 are unchanged.
- **TLA+ model `OapAnnotate`**: annotations next to one resource and one register, with seven properties and four variants that must fail. The model moved one check: whether an operation was committed has to be checked by the register against what it has persisted, not by the arbiter against its view.
- **USP profile draft 0.5** (28 Dec 2026). Section 2.9: `POST /operations/{operation_id}/annotations`; the lookup returns `annotations`. Optional; a business that serves it declares `annotations` and `annotation_window_seconds`.
- **Reference arbiter**: serves annotations, with `--annotate-window` and an optional `--connector-token`.
- **`oap-check` 0.5.0**: checks P8 and P9 (annotations) and F5 and F6 (a replaced instance, the window after a cancellation). 24 checks.

## 2026-W52

- **Specification draft 0.3** (23 Dec 2026). New Section 5.4, rules 15 to 21, for operations whose outcome the agent does not know: one identifier creates at most one hold; a lookup by operation identifier; "unknown" is the agent's view, never a state in the register; an empty lookup proves nothing before the request's deadline; a request deadline; a retention period that covers the request window; evidence only advances. From the discussion in [AAIF Agentic Commerce WG issue #15](https://github.com/aaif/wg-agentic-commerce/issues/15) with Sascha Witaseck, minikwave and Dr. Islam Gouda. Rules 1 to 14 are unchanged; rules 15 to 21 are not in the models yet.
- **USP profile draft 0.4** (23 Dec 2026). `GET /operations/{operation_id}/allocation`, the `OAP-Not-After` header and the `deadline_passed` refusal; the capability entry declares `request_window_seconds` and `operation_retention_seconds`. Claiming the profile now requires the lookup.
- **Reference arbiter**: serves the lookup and honours `OAP-Not-After`. Refusals are now kept in the register file under their identifier, so they survive a restart and a takeover. A replaced instance refuses lookups instead of answering from its old view. **Fix:** a repeated hold request after the hold had lapsed was answered with the old hold still `active`; it now returns `expired`.
- **`oap-check` 0.4.0**: checks P5 (lookup of a lost response, `no_record`), P6 (request deadline) and P7 (retry after expiry). P7 fails against the arbiter without the fix above.

## 2026-W51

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
