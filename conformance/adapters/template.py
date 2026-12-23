# Copyright 2026 The Open Allocation Protocol Authors
# SPDX-License-Identifier: Apache-2.0
"""Template of an adapter: check a booking system that does not speak USP REST.

Copy this file, fill in the five calls with your own API, and run:

    python conformance/oap_check.py --base-url https://sandbox.your-api.example \
           --adapter my_adapter.py --service-id VENUE --slots SLOT_1,SLOT_2,SLOT_3

`Adapter`, `ok`, `refused`, `unsupported` and `Skip` are provided by oap_check.
`self.c.call(method, path, body, key)` sends JSON and returns a Response with
`.status` and `.body`; use your own client instead if you prefer. `self.service`
is the --service-id value. `key` is the idempotency key of the operation:
pass it to your API in whatever field it uses for that.

Return ok(hold={"id": ..., "status": "active"}) or ok(booking={"id": ...,
"slot_id": ..., "status": "confirmed" | "canceled"}), or refused("slot_unavailable").
The words your API uses do not matter; map them to these.
"""


class MyAdapter(Adapter):  # noqa: F821 - provided by oap_check
    def profile(self):
        return {}

    def hold(self, slot, key, spots=1, previous=False, not_after=None):
        # not_after: an RFC 3339 time after which the hold must not be granted (check P6).
        r = self.c.call("POST", f"/v1/venues/{self.service}/locks",
                        {"time_slot": slot, "covers": spots, "request_id": key})
        if r.status == 409:
            return refused("slot_unavailable")  # noqa: F821
        return ok(hold={"id": r.body["lock_token"], "status": "active"})  # noqa: F821

    def release(self, hold_id):
        self.c.call("DELETE", f"/v1/locks/{hold_id}")
        return ok(hold={"id": hold_id, "status": "released"})  # noqa: F821

    def book(self, slot, hold_id=None, key=None, previous=False):
        r = self.c.call("POST", f"/v1/venues/{self.service}/reservations",
                        {"time_slot": slot, "lock_token": hold_id, "request_id": key or hold_id})
        if r.status == 409:
            return refused("slot_unavailable")  # noqa: F821
        if r.status == 410:
            return refused("hold_expired")  # noqa: F821
        return ok(booking={"id": r.body["reservation_id"], "slot_id": slot, "status": "confirmed"})  # noqa: F821

    def get_booking(self, booking_id):
        r = self.c.call("GET", f"/v1/reservations/{booking_id}")
        status = "canceled" if r.body.get("state") == "CANCELLED" else "confirmed"
        return ok(booking={"id": booking_id, "slot_id": r.body.get("time_slot"), "status": status})  # noqa: F821

    def cancel(self, booking_id, key):
        self.c.call("POST", f"/v1/reservations/{booking_id}/cancel", {"request_id": key})
        return ok(booking={"id": booking_id, "status": "canceled"})  # noqa: F821

    # Calls this system does not have: the checks that need them are skipped.
    reschedule = evidence = lookup = chain_prepare = chain_decide = unsupported  # noqa: F821
    create_slots = advance_clock = takeover = unsupported  # noqa: F821
