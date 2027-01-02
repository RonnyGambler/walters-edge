# F3a.10.60 — Provider-source eligibility validator

Date: 2027-01-02
Branch: `provider-source-eligibility-validator`

## Change

Added a pure, persistence- and network-independent provider eligibility contract.

The validator requires explicit commercial permission, betting permission, and upstream-rights clearance for every source. Each intended use (public display, redistribution, derived data, model training, historical storage) is checked independently. Unknown and denied permissions both fail closed.

It also requires source/competition scope, terms and license metadata, a timezone-aware license review timestamp, provider ID namespace, event-time semantics, correction policy, schema version and normalizer version. Point-in-time evaluation additionally requires documented availability-time semantics.

## Tests

Regression tests cover:
- unknown/denied commercial, betting and upstream rights;
- use-specific permission checks;
- missing availability timestamps for point-in-time evaluation;
- unsupported intended uses;
- incomplete metadata and naive timestamps;
- invalid tri-state rights values and attribution.

## Scope

No provider calls, credentials, network adapters, database writes, migrations, imported data, backfills, Neon changes, model activation, deployment or Cloudflare work.

The validator is a technical guard, not legal advice or independent verification of license claims. Human review must establish that the recorded permissions actually cover the named sport, competition, territory and product use.
