# Store402 Kit

An independent, dependency-free Python preflight toolkit for examining offline
x402 v2 HTTP payment-required fixtures before an API integration. No wallet,
API key, signing, network request, facilitator, or payment execution is needed.
[Read in French](README.fr.md).

The target is **structural validation of the HTTP challenge**, not full x402
conformance, cryptographic validation, asset/chain existence, settlement, or
financial safety. Validate a sanitized local capture or one of the synthetic
examples. A passing fixture is not permission to pay. The toolkit does not
contact the URL described by the fixture.

Relevant public specifications:

- [x402 v2 message structure](https://github.com/x402-foundation/x402/blob/main/specs/x402-specification-v2.md)
- [x402 v2 HTTP transport](https://github.com/x402-foundation/x402/blob/main/specs/transports-v2/http.md)

The project implements original code against these public specifications. It
is not an official SDK or certification service. Test fixtures use synthetic
identifiers and reserved domains, never production service or account details.

See [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), and
[MIT license](LICENSE).

## Quickstart (Python 3.9+)

No dependency installation is required. From the repository root:

```sh
python3 -m store402_kit demo
python3 -m store402_kit check fixtures/valid.json --json
python3 -m unittest discover -s tests -v
```

Generate an independent synthetic example with `python3 -m store402_kit sample`.
`check` accepts a regular local UTF-8 JSON file (maximum 64 KiB), not a URL.
Exit status is 0 for a structurally valid fixture, 1 for a validation finding,
and 2 for an input or CLI error. JSON reports contain `valid`,
`acceptance_count`, and `issues` (static diagnostic codes, paths and messages).

## Fixture format

The included example is a JSON object with:

- `status`: integer `402`.
- `headers`: array of two-string arrays `[name, value]`. Arrays preserve
  duplicate headers. There must be exactly one case-insensitive
  `PAYMENT-REQUIRED` header. The value is canonical standard base64 containing
  UTF-8 JSON, maximum 8,190 encoded bytes.
- `expected`: optional local price policy with `scheme`, `network`, `asset`,
  and `payTo` exact strings and exactly one of `amount` or `max_amount` as a
  bounded nonnegative JSON integer in atomic units (not floats, not booleans).
  The amount in the decoded protocol header is instead a decimal digit string.
  The check requires the identity and chosen price policy to match the same
  acceptance; a price on a different network does not satisfy the policy.

The decoded v2 object requires `x402Version: 2`, a resource with an absolute
HTTP(S) URL without userinfo, and a nonempty `accepts` array. The kit checks
required fields and syntactic CAIP-2 network identifiers; it supports the
`exact` scheme only, requires integer positive timeout, and caps amount length
and JSON nesting for reproducible local validation. Unsupported schemes and
other scope mismatches produce findings rather than certification. Optional
fields are partly shape-checked; unknown extensions are not interpreted.
Resource URL syntax alone does not establish safety, reachability, ownership,
asset validity, address validity, authorization or settlement. The synthetic
network/asset/recipient examples are deliberately not chain addresses.

Python library users can import `validate_fixture` from `store402_kit.validate`
and pass their own sanitized local dictionary. CLI limits apply to input files;
callers using the library directly should independently bound input size and
avoid passing private or identifying data. This version does not simulate
facilitator verification, middleware behavior, browser CORS, or actual HTTP.

For a negative example, `python3 -m store402_kit check fixtures/invalid-price.json --json`
returns status 1 because the expected price differs from the synthetic challenge.
