# Contributing

Thank you for helping. Everything happens in public, in this repository's issues and pull requests.

## Developer Certificate of Origin (DCO)

Every commit must be signed off. Signing off certifies the [Developer Certificate of Origin](https://developercertificate.org/):

```
git commit -s -m "your message"
```

By contributing you agree that your contribution is licensed under the [Apache License 2.0](LICENSE).

## Changes to the specification

Changes to the protocol's behaviour go through a public proposal:

1. Open an issue using the **Specification proposal** template. Describe the problem, the proposed change and its effect on safety properties.
2. Discuss until there is rough agreement.
3. Open a pull request.

A pull request that changes the specification is merged only when:

- the TLA+ model in `tla/` is updated to match;
- the model checker passes on the updated model;
- new or updated traces are added to the conformance suite;
- the decision rules in [GOVERNANCE.md](GOVERNANCE.md) are met.

## Other changes

Bug fixes, documentation, SDKs and tooling follow normal review: one maintainer approval and passing checks.

## Security issues

Do not open public issues for vulnerabilities. See [SECURITY.md](SECURITY.md).
