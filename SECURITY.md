# Security policy

## Reporting a vulnerability

Do not open a public issue. Report vulnerabilities privately in either of two ways:

- [GitHub private vulnerability reporting](../../security/advisories/new) for this repository;
- email to ignacio@datafarmnet.com, with "OAP security" in the subject.

We acknowledge reports within 3 working days and agree a disclosure date with the reporter. Our default is coordinated disclosure within 90 days.

## Scope

Security issues include anything that breaks the protocol's guarantees, such as:

- double allocation;
- execution with a stale or revoked grant;
- forged or unverifiable evidence;
- commitments outside a mandate.

Issues in implementations, SDKs and the build pipeline are also in scope.

## Practices

- Dependencies and CI actions are pinned by digest.
- Releases are signed.
- The conformance suite includes failure cases: partitions, isolated certifiers, stale tokens and connectors that do not confirm a new epoch.
