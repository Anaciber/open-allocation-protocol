# Specification

- [`OAP-0.2-draft.md`](OAP-0.2-draft.md): draft 0.2 of the protocol's commitment semantics, written from the TLA+ models in [`tla/`](../tla/).
- [`profiles/usp/`](profiles/usp/): draft 0.3 of the OAP profile for the Universal Scheduling Protocol (USP). It maps USP holds, bookings, reschedules and UCP-native checkout onto the OAP rules and adds optional evidence, which can be signed, and chained reservations.

The semantics draft defines states, transitions and the rules an implementation must keep. It does not define a wire format of its own: the USP profile uses USP's. See the draft's last section for what is still open, and [ROADMAP.md](../ROADMAP.md) for what comes next.
