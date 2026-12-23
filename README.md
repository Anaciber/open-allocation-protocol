# Open Allocation Protocol (OAP)

OAP is an open protocol that lets AI agents request, hold and release real-world and digital resources with a formal guarantee that **no resource is ever committed twice**.

It is meant for any agent that books, reserves or claims something on behalf of a person or an organization, for example:

- time slots, rooms and courts;
- vehicles and loading docks;
- compute and inference capacity;
- budget units.

> **Status: early development (0.x).** Draft 0.3 of the commitment semantics, the TLA+ safety models, a profile for the Universal Scheduling Protocol, a single-node reference arbiter and a checker for running servers are published for review. Nobody outside the project has reviewed them yet (see [ROADMAP.md](ROADMAP.md)).

## What OAP defines

- **Five operations on a resource:**
  - **availability query**: a non-binding check of whether a resource is free;
  - **hold**: set a resource aside for one operation, for a limited time;
  - **confirm**: turn a hold into a commitment;
  - **release**: give up a hold;
  - **cancel**: undo a commitment.
- **Chained reservations.** Resources of several owners are committed together or not at all.
- **Epochs and a fence.** Every transition is a record with an epoch. The register refuses records from an arbiter that has been replaced, so a stale hold or commitment is never written after a failover.
- **A record for every transition.** It says which operation moved the resource from which state to which.
- **Outcomes an agent can look up.** An agent that lost a response looks up its operation identifier instead of asking again with a new one. A request can carry a deadline after which it is not granted, and the business says how long it keeps outcomes.

Evidence of a hold or a booking can be signed by the business that answers (USP profile, Section 7.1). Binding a record to the buyer's mandate, compatible with AP2 and Verifiable Intent, is planned and not specified yet.

## What the project ships

| Part | Folder | State |
|---|---|---|
| Specification | [`spec/`](spec/) | draft 0.3 of the commitment semantics |
| Profile for the Universal Scheduling Protocol (USP) | [`spec/profiles/usp/`](spec/profiles/usp/) | draft 0.4, not yet reviewed outside the project |
| TLA+ model and safety properties | [`tla/`](tla/) | published, checked with TLC |
| Reference arbiter, single node, in Python | [`arbiter/python/`](arbiter/python/) | works; written to be read and tested against |
| Reference arbiter in Rust, replicated | [`arbiter/`](arbiter/) | in preparation |
| `oap-check`, a checker for running USP servers | [`conformance/`](conformance/) | 20 checks, written by hand from the rules |
| Conformance suite generated from the model's traces | [`conformance/`](conformance/) | planned |
| MCP server, A2A skill, SDKs in Rust, TypeScript and Python | `sdk/` | planned |

## Try it today

**Check your own booking system.** If it speaks USP and supports holds, point the checker at a test instance. It needs nothing from OAP:

```
python conformance/oap_check.py --base-url https://test.your-business.example \
       --service-id YOUR_SERVICE --slots FREE_SLOT_1,FREE_SLOT_2,FREE_SLOT_3
```

**Run the reference arbiter and watch the fence work:**

```
cd arbiter/python
python -m oap_arbiter --test-control --sign &
python ../../conformance/oap_check.py --base-url http://127.0.0.1:8377 --test-control
```

**Your API is not USP?** Map your hold, book and cancel calls in a fifty-line adapter ([template](conformance/adapters/template.py)) and run the same checks. Then add your result, pass or fail, to the [results board](conformance/RESULTS.md).

Start the arbiter again with `--no-fence` and the checker reports a double allocation. See [`arbiter/`](arbiter/) and [`conformance/`](conformance/).

Two hosted services by Data Farm Network also let agents try the same hold-or-conflict behaviour:

- **Genius Lock**, free locks for AI agents, listed in the official MCP Registry as [`com.datafarmnet/genius-lock`](https://registry.modelcontextprotocol.io/v0/servers?search=com.datafarmnet). Every request gets the resource or a clean conflict; nothing is held twice.
- **Signed usage metrics**: [collisions prevented and lock operations](https://dfn-investor-desk.ignacio-89b.workers.dev/api/metrics), as JSON signed with Ed25519 ([public key](https://dfn-investor-desk.ignacio-89b.workers.dev/.well-known/jwks.json)).

These services are not the reference implementation and are not part of this repository.

## How it relates to MCP and A2A

- **MCP** and **A2A** let agents call tools and talk to each other.
- **OAP** makes the commitments agents make through them exclusive and verifiable.

OAP is exposed to agents as MCP tools and as an A2A skill.

## Implementations

The conformance suite is the contract. Any implementation that passes it, whether in software or in hardware, can claim OAP conformance. The suite does not exist yet: today's checker is a first step, and passing it is evidence, not a claim.

The rules are the same in both cases. What changes is where the fence runs:

- **In software**, as in the [reference arbiter](arbiter/) in this repository. The guarantee is as strong as the system around it.
- **In hardware**, where a circuit executes the fence and a record that breaks the rule cannot be written, whatever the surrounding software does. Data Farm Network is building such an implementation, Pranaxis, on FPGA. It is a separate, proprietary product and is not part of this repository.

## Governance and contributing

- [GOVERNANCE.md](GOVERNANCE.md): how decisions are made.
- [CONTRIBUTING.md](CONTRIBUTING.md): contributions are signed off under the DCO.
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md): expected conduct.
- [SECURITY.md](SECURITY.md): how to report vulnerabilities.
- [MAINTAINERS.md](MAINTAINERS.md): who maintains the project.

The project intends to apply to the Agentic AI Foundation (AAIF) as a Sandbox project. See [THESIS.md](THESIS.md). It is **not** an AAIF project today.

## License

[Apache License 2.0](LICENSE), for code and specification alike.
