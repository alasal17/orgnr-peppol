# orgnr-peppol

Find out whether a Norwegian company can receive an EHF invoice. Python 3.10 or newer, no dependencies.

```bash
pip install git+https://github.com/alasal17/orgnr-peppol
```

The package is not on PyPI.

Last verified against live registries: 2026-12-31 (Enhetsregisteret, and Peppol through both DNS resolvers).
A [weekly check](https://github.com/alasal17/orgnr-peppol/actions/workflows/live.yml) repeats it.

## Command line

```console
$ orgnr-peppol 991825827 "NO 923 609 016 MVA" 123456789
991825827	DIGITALISERINGSDIREKTORATET	accepts EHF invoices
923609016	EQUINOR ASA	accepts EHF invoices
123456789	invalid number
```

`--json` prints an array. `null` means not known, never "no":

```console
$ orgnr-peppol --json 991825827
[
  {
    "orgnr": "991825827",
    "valid": true,
    "in_register": true,
    "name": "DIGITALISERINGSDIREKTORATET",
    "deleted": null,
    "main_unit": null,
    "registered": true,
    "accepts_invoice": true,
    "smp": "https://smp.elma-smp.no",
    "error": null
  }
]
```

Exit code: `0` every lookup got an answer, `1` a lookup failed, `2` wrong usage. An invalid number is an answer.

## Python

```python
from orgnr_peppol import LookupFailed, company, extract_orgnrs, peppol, valid_orgnr

valid_orgnr("991825827")                # True
extract_orgnrs("NO 991 825 827 MVA")    # ['991825827']
company("991825827")["navn"]            # 'DIGITALISERINGSDIREKTORATET'

try:
    peppol("991825827")                 # Peppol(registered=True, accepts_invoice=True, smp='https://smp.elma-smp.no')
except LookupFailed:
    ...                                 # no certain answer, try again later
```

| Function | Returns |
| --- | --- |
| `valid_orgnr(n)` | `True` when `n` is nine digits with a correct check digit |
| `extract_orgnrs(text)` | Organisation numbers in free text or CSV. Keeps numbers with a wrong check digit, skips foreign VAT numbers |
| `company(n)` | The raw record from Enhetsregisteret, or `None`. Deleted units have `slettedato` |
| `companies(list)` | The same for many numbers, as a dict |
| `main_unit(record)` | The main unit's number when the record is a sub-unit, else `None` |
| `peppol(n)` | `Peppol(registered, accepts_invoice, smp)` |

`company` and `peppol` raise `ValueError` for an invalid number. All lookups raise `LookupFailed` when there is no
certain answer. Set `orgnr_peppol.TIMEOUT` (seconds per request, default 15) to wait less.
One Peppol lookup makes up to three requests.

## How it works

1. The check digit is verified (modulus 11).
2. The receiver's SMP is found through a DNS NAPTR record in the Peppol production zone. The name is the Base32 SHA-256
   hash of `0192:<number>`
   ([Policy for use of Identifiers 4.4.0](https://docs.peppol.eu/edelivery/policies/Peppol-EDN-Policy-for-use-of-identifiers-4.4.0-2025-02-06.pdf), policy 7).
3. The SMP is asked which documents the receiver accepts
   ([SMP 1.4.0](https://docs.peppol.eu/edelivery/smp/Peppol-EDN-Service-Metadata-Publishing-1.4.0-2025-02-06.pdf)).
   `accepts_invoice` is true when BIS Billing 3.0 invoices are listed.

The numbers you look up go to Brønnøysundregistrene and the receiver's SMP. DNS goes over HTTPS to Cloudflare, or Google
if Cloudflare fails, and they see the hash.

## What it does not do

- It does not send or validate invoices.
- It does not check credit notes, other document types, or the Peppol test network.
- It does not prove who wrote the SMP's answer beyond ordinary HTTPS.
- It does not look up the main unit for you. A sub-unit is often missing from Peppol while its main unit is registered.
- It does not cache or limit the number of requests.

SMP addresses come from DNS, so requests to private networks are blocked. DNS could still change between the check
and the request. On a server, also block internal addresses in the outbound firewall.

## Development

```bash
pip install -e . mypy
python -m unittest discover tests    # no network needed
python -m unittest tests/live.py     # known answers from the live registries
mypy --strict src
```

When the live check passes, set the date at the top to today. GitHub turns the weekly check off after 60 days without a
commit in a public repository. Turn it on again under Actions.

Built and maintained by [Anez](https://anez.no). Not affiliated with OpenPeppol, Digdir or Brønnøysundregistrene.
Company data: Brønnøysundregistrene, Norwegian Licence for Open Government Data (NLOD). Code: [MIT](LICENSE).
