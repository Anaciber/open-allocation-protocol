# Specification

- [`OAP-0.4-draft.md`](OAP-0.4-draft.md): draft 0.4 of the protocol's commitment semantics. Rules 1 to 14 and 22 to 26 are written from the TLA+ models in [`tla/`](../tla/); rules 15 to 21 cover operations whose outcome the agent does not know; rules 22 to 26 cover annotations.
- [`profiles/usp/`](profiles/usp/): draft 0.5 of the OAP profile for the Universal Scheduling Protocol (USP). It maps USP holds, bookings, reschedules and UCP-native checkout onto the OAP rules, adds a lookup by operation identifier and a request deadline, and adds optional evidence, which can be signed, annotations and chained reservations.

The semantics draft defines states, transitions and the rules an implementation must keep. It does not define a wire format of its own: the USP profile uses USP's. See the draft's last section for what is still open, and [ROADMAP.md](../ROADMAP.md) for what comes next.
