# Vendored schemas

`sarif-2.1.0.json` is the official SARIF 2.1.0 schema, taken from
<https://json.schemastore.org/sarif-2.1.0.json> on 2026-12-28 (112,469 bytes, sha256
`c96eb2d311c37b0a38cbd18c52d79a68f778bbd2d831abed7412d9850740f785`). It is vendored so the test suite can validate the export without
network access: a tool that runs offline should not have a test that fails in a lab
with no egress.

If the upstream schema changes, replace the file and update the hash and the date here.
