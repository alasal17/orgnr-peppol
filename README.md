# orgnr-peppol

Find out whether a Norwegian company can receive an EHF invoice. Pure Python, no dependencies.

```bash
orgnr-peppol 991825827 923609016
```

```python
from orgnr_peppol import company, extract_orgnrs, peppol, valid_orgnr

valid_orgnr("991825827")                      # True
extract_orgnrs("NO 991 825 827 MVA")          # ['991825827']
company("991825827")["navn"]                  # record from Enhetsregisteret
peppol("991825827").accepts_invoice           # True or False
```

A lookup that fails raises `LookupFailed`. It is never reported as "not registered".

## How it works
1. The check digit is verified (modulus 11).
2. The Peppol directory is found through a DNS NAPTR record, over HTTPS (Cloudflare, then Google).
3. The receiver's SMP is asked whether it accepts BIS Billing 3.0 invoices.

SMP addresses come from DNS, so requests to private networks are blocked. DNS could still change between the check
and the request. On a server, also block internal addresses in the outbound firewall.

## Tests
```bash
python -m pip install -e . && python -m unittest discover tests
```

Company data: Brønnøysundregistrene, Norwegian Licence for Open Government Data (NLOD). Code: MIT.
