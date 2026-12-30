"""Validate Norwegian organisation numbers, look them up in Brønnøysund, and check Peppol/EHF reachability.

No third-party dependencies.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

__version__ = "0.1.0"
__all__ = ["valid_orgnr", "extract_orgnrs", "company", "companies", "Peppol", "peppol", "LookupFailed"]

BRREG = "https://data.brreg.no/enhetsregisteret/api/enheter"
SML_ZONE = "participant.sml.prod.tech.peppol.org"
SCHEME = "iso6523-actorid-upis"
DOH = ("https://cloudflare-dns.com/dns-query", "https://dns.google/resolve")
INVOICE_MARK = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2::Invoice##"
BILLING_MARK = "urn:fdc:peppol.eu:2017:poacc:billing:3.0::"
MAX_BODY = 5_000_000
TIMEOUT = 15


class LookupFailed(Exception):
    """The lookup gave no certain answer. Never treat this as "not registered"."""


@dataclass(frozen=True)
class Peppol:
    registered: bool
    accepts_invoice: bool
    smp: str | None = None


def valid_orgnr(n: str) -> bool:
    """Nine digits with a correct modulus-11 check digit."""
    if not re.fullmatch(r"[0-9]{9}", n or ""):
        return False
    s = sum(int(d) * w for d, w in zip(n, (3, 2, 7, 6, 5, 4, 3, 2)))
    k = (11 - s % 11) % 11
    return k != 10 and k == int(n[8])


def extract_orgnrs(text: str) -> list[str]:
    """Pick organisation numbers out of free text or CSV. "NO 991 825 827 MVA" works.

    Longer digit runs (phone, account, KID) are skipped. Nine digits with a wrong
    check digit are kept, so typos stay visible to the caller.
    """
    found = re.finditer(r"(?<![0-9])(?:[0-9]{9}|[0-9]{3}[ .\u00a0][0-9]{3}[ .\u00a0][0-9]{3})(?![0-9])", text)
    return list(dict.fromkeys(re.sub(r"[^0-9]", "", m.group()) for m in found))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_direct = urllib.request.build_opener(_NoRedirect)


def _get(url: str, accept: str = "application/json", opener=None) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "orgnr-peppol/0.1"})
    with (opener or urllib.request.build_opener()).open(req, timeout=TIMEOUT) as r:
        body = r.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise LookupFailed("response too large")
    return body


def companies(orgnrs: list[str], get=_get) -> dict[str, dict]:
    """Raw records from Enhetsregisteret, keyed by organisation number. Unknown numbers are left out."""
    nums, found = [n for n in dict.fromkeys(orgnrs) if valid_orgnr(n)], {}
    for i in range(0, len(nums), 100):
        q = urllib.parse.urlencode({"organisasjonsnummer": ",".join(nums[i:i + 100]), "size": 100})
        try:
            data = json.loads(get(f"{BRREG}?{q}"))
        except (OSError, ValueError) as e:
            raise LookupFailed(str(e)) from e
        for e in data.get("_embedded", {}).get("enheter", []):
            found[e["organisasjonsnummer"]] = e
    return found


def company(orgnr: str, get=_get) -> dict | None:
    return companies([orgnr], get).get(orgnr)


def sml_name(orgnr: str) -> str:
    digest = hashlib.sha256(f"0192:{orgnr}".encode()).digest()
    return f"{base64.b32encode(digest).decode().rstrip('=')}.{SCHEME}.{SML_ZONE}"


def parse_naptr(doc: dict) -> str | None:
    """SMP address, None on NXDOMAIN, LookupFailed on anything else."""
    if doc.get("Status") == 3:
        return None
    if doc.get("Status") != 0:
        raise LookupFailed(f"DNS status {doc.get('Status')}")
    for a in doc.get("Answer", []):
        if a.get("type") == 35 and "meta:smp" in a.get("data", "").lower():
            m = re.search(r"!.*?!(https?://[^!]+)!", a["data"])
            if m:
                return m.group(1).rstrip("/")
    raise LookupFailed("unexpected DNS answer")


def find_smp(orgnr: str, get=_get) -> str | None:
    last: Exception = LookupFailed("DNS")
    for base in DOH:
        try:
            q = urllib.parse.urlencode({"name": sml_name(orgnr), "type": "NAPTR"})
            return parse_naptr(json.loads(get(f"{base}?{q}", "application/dns-json")))
        except (LookupFailed, OSError, ValueError) as e:
            last = e
    raise LookupFailed(str(last))


def assert_public(url: str) -> None:
    """The SMP address comes from DNS: only HTTP(S) to public addresses is allowed (SSRF guard)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.port not in (None, 80, 443):
        raise LookupFailed("invalid SMP address")
    for info in socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise LookupFailed("SMP points to a private network")


def accepts_invoice(service_group: str) -> bool:
    t = urllib.parse.unquote(service_group)
    return any(INVOICE_MARK in h and BILLING_MARK in h and "conformant" not in h
               for h in re.findall(r'href="([^"]+)"', t))


def _smp_get(url: str) -> bytes:
    assert_public(url)
    return _get(url, "*/*", _direct)  # ELMA answers 406 to application/xml


def peppol(orgnr: str, get=_get, smp_get=_smp_get) -> Peppol:
    """Is the company in Peppol, and can it receive a BIS Billing 3.0 invoice (EHF)?"""
    if not valid_orgnr(orgnr):
        raise ValueError("invalid organisation number")
    smp = find_smp(orgnr, get)
    if smp is None:
        return Peppol(False, False)
    pid = urllib.parse.quote(f"{SCHEME}::0192:{orgnr}", safe="")
    try:
        return Peppol(True, accepts_invoice(smp_get(f"{smp}/{pid}").decode("utf-8", "replace")), smp)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return Peppol(True, False, smp)
        raise LookupFailed(f"SMP answered {e.code}") from e
    except OSError as e:
        raise LookupFailed(str(e)) from e
