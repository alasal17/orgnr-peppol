# Changelog

## 0.2.0 (not released)

Fixed answers that could wrongly say a company cannot receive invoices:
- "Not registered" now requires a reply from Peppol's own DNS zone. An NXDOMAIN from anywhere else raises `LookupFailed`.
- Cut-off responses, error pages sent with status 200, and answers about another participant raise `LookupFailed`.
- Protocol errors, malformed SMP addresses and unexpected JSON raise `LookupFailed` instead of crashing.
- `TIMEOUT` limits the whole response body, not only the gap between packets.

Changed:
- Foreign VAT numbers such as `DE991825827` are no longer read as Norwegian numbers.
- `company` and `companies` also find sub-units and deleted units. `company` raises `ValueError` for an invalid number.
- SMP addresses must use HTTPS on port 443, as Peppol SMP 1.4.0 requires.
- The command shows the Peppol answer even when Enhetsregisteret is down, and rejects input it cannot read.

Added:
- `--json` and `--version`, `main_unit`, and type information (`py.typed`).
- A weekly check against the live registries (`tests/live.py`), and a secret scan of the git history.

## 0.1.0 (not released)

First version.
