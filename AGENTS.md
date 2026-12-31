# Agent guidance

Store402 Kit is an independent, offline validator of synthetic or user-supplied
x402 v2 HTTP fixtures. Work only in this repository. Python 3.9+ standard library
only. Strict bounded input parsing, structured diagnostics, deterministic offline
tests, and no secret-bearing payloads in logs. Do not fetch any live URL, make
payment requests, sign transactions, connect wallets, or include production data,
private sources, real credentials or private configuration. No claims of complete
protocol, cryptographic or financial validation. Consult the public specification
and preserve provenance and original-license terms. Test with
`python3 -m unittest discover -s tests -v`. Do not deploy or publish without
owner approval.
