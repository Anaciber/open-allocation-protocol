# Changelog

Weekly status notes live in [`status/`](status/). This file lists notable changes.

## 2026-W51

- **Specification draft 0.2** (15 Dec 2026): one vocabulary across the README, the commitment semantics, the USP profile and the models. The semantics draft gains a Vocabulary section; the README's list of operations now matches it.
- Draft 0.1 of the commitment semantics published in `spec/` (15 Dec 2026).
- Draft 0.1 of the OAP profile for the Universal Scheduling Protocol (USP) published in `spec/profiles/usp/`, with an OpenAPI description of its two optional additions (evidence and chained reservations).
- README: software and hardware implementations of the fence.
- TLA+ safety models published in `tla/`: single register, majority-replicated register with cancellation, and chained reservation across owners. Checked with TLC; results and failing variants in `tla/README.md`.

## 2026-W50

- Governance documents, roadmap and thesis published (8 Dec 2026).
- "Try it today" section: Genius Lock in the official MCP Registry and signed usage metrics.
- Weekly status notes started.
