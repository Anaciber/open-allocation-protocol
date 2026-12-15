# Open Allocation Protocol (OAP)

OAP is an open protocol that lets AI agents request, hold and release real-world and digital resources with a formal guarantee that **no resource is ever committed twice**.

It is meant for any agent that books, reserves or claims something on behalf of a person or an organization, for example:

- time slots, rooms and courts;
- vehicles and loading docks;
- compute and inference capacity;
- budget units.

> **Status: early development (0.x).** A first draft of the commitment semantics, the TLA+ safety models and a profile for the Universal Scheduling Protocol are published for review. The reference arbiter and the conformance suite are still in preparation (see [ROADMAP.md](ROADMAP.md)).

## What OAP defines

- **Four operations:**
  - **request**: ask for a resource;
  - **grant**: an exclusive commitment;
  - **revoke**: cancel a grant;
  - **dry-run query**: a non-binding check of whether a request would be granted.
- **Epochs and fencing tokens.** Connectors check them at the point of execution, so a stale grant is never executed after a failover.
- **Signed evidence for every grant and revocation.** It records who committed what, when, and under which mandate.
- **Mandate binding** compatible with AP2 and Verifiable Intent.

## What the project ships

| Part | Folder | State |
|---|---|---|
| Specification | [`spec/`](spec/) | draft 0.1 of the commitment semantics |
| Profile for the Universal Scheduling Protocol (USP) | [`spec/profiles/usp/`](spec/profiles/usp/) | draft 0.1, not yet reviewed outside the project |
| TLA+ model and safety properties | [`tla/`](tla/) | models 0.1 and 0.2 published, checked with TLC |
| Reference arbiter in Rust | [`arbiter/`](arbiter/) | in preparation |
| Conformance suite generated from the model's traces | [`conformance/`](conformance/) | planned |
| MCP server, A2A skill, SDKs in Rust, TypeScript and Python | `sdk/` | planned |

## Try it today

While the specification and the reference arbiter are prepared, two hosted services by Data Farm Network let agents try the same grant-or-conflict behaviour:

- **Genius Lock**, free locks for AI agents, listed in the official MCP Registry as [`com.datafarmnet/genius-lock`](https://registry.modelcontextprotocol.io/v0/servers?search=com.datafarmnet). Every request gets the resource or a clean conflict; nothing is held twice.
- **Signed usage metrics**: [collisions prevented and lock operations](https://dfn-investor-desk.ignacio-89b.workers.dev/api/metrics), as JSON signed with Ed25519 ([public key](https://dfn-investor-desk.ignacio-89b.workers.dev/.well-known/jwks.json)).

These services are not the reference implementation and are not part of this repository.

## How it relates to MCP and A2A

- **MCP** and **A2A** let agents call tools and talk to each other.
- **OAP** makes the commitments agents make through them exclusive and verifiable.

OAP is exposed to agents as MCP tools and as an A2A skill.

## Implementations

The conformance suite is the contract. Any implementation that passes it, whether in software or in hardware, can claim OAP conformance.

The rules are the same in both cases. What changes is where the fence runs:

- **In software**, as in the reference arbiter planned in this repository. The guarantee is as strong as the system around it.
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
