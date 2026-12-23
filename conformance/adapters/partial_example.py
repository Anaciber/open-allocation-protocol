# Copyright 2026 The Open Allocation Protocol Authors
# SPDX-License-Identifier: Apache-2.0
"""A working adapter, used in CI: USP REST for a system without reschedule, evidence, lookups or chains.

It shows what a run looks like for a booking system that offers only part of
what the checker can ask: the checks it cannot answer are skipped, not failed.
"""


class PartialUsp(Adapter):  # noqa: F821 - provided by oap_check
    def profile(self):
        return {}

    reschedule = evidence = lookup = chain_prepare = chain_decide = unsupported  # noqa: F821
