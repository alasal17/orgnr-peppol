"""Validate Norwegian organisation numbers, look them up in Brønnøysund, and check Peppol/EHF reachability.

No third-party dependencies.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

__version__ = "0.2.0"
__all__ = ["valid_orgnr", "extract_orgnrs", "company", "companies", "main_unit", "Peppol", "peppol", "LookupFailed"]

BRREG = "https://data.brreg.no/enhetsregisteret/api"
SML_ZONE = "participant.sml.prod.tech.peppol.org"
SCHEME = "iso6523-actorid-upis"
DOH = ("https://cloudflare-dns.com/dns-query", "https://dns.google/resolve")
BILLING_INVOICE = ("urn:oasis:names:specification:ubl:schema:xsd:Invoice-2::Invoice##"
                   "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0::")
SUB_UNIT_FORMS = ("BEDR", "AAFY")
MAX_BODY = 5_000_000
TIMEOUT = 15.0  # seconds per request
NETWORK_ERRORS = (OSError, ValueError, http.client.HTTPException)

# Nine digits, or 3-3-3 with separators on one line. Group 1 is a foreign VAT prefix: "DE991825827" is German.
_NUMBER = re.compile(
    r"(?<![0-9])(\b(?:FR[ ]?[0-9A-Z]{2}|BG|CHE|CZ|DE|EE|EL|GB|LT|NL|PT|RO|XI)[ -]?)?"
    r"(?:[0-9]{9}|[0-9]{3}[ .\u00a0][0-9]{3}[ .\u00a0][0-9]{3})(?![0-9])")


class LookupFailed(Exception):
    """The lookup gave no certain answer. Never treat this as "not registered"."""


@dataclass(frozen=True)
class Peppol:
    """`accepts_invoice` is about BIS Billing 3.0 invoices (EHF Billing 3.0), not other Peppol documents."""

    registered: bool
    accepts_invoice: bool
    smp: str | None = None


def valid_orgnr(n: str) -> bool:
    """Nine digits with a correct modulus-11 check digit. Says nothing about whether the number is in use."""
    if not re.fullmatch(r"[0-9]{9}", n or ""):
        return False
    s = sum(int(d) * w for d, w in zip(n, (3, 2, 7, 6, 5, 4, 3, 2)))
    k = (11 - s % 11) % 11
    return k != 10 and k == int(n[8])


def extract_orgnrs(text: str) -> list[str]:
    """Pick organisation numbers out of free text or CSV. "NO 991 825 827 MVA" works.

    Unbroken longer digit runs (phone, account, KID) and foreign VAT numbers are skipped.
    Nine digits with a wrong check digit are kept, so typos stay visible to the caller.
    """
    return list(dict.fromkeys(re.sub(r"[^0-9]", "", m[0]) for m in _NUMBER.finditer(text) if not m[1]))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_direct = urllib.request.build_opener(_NoRedirect)


def _get(url: str, accept: str = "application/json", opener: urllib.request.OpenerDirector | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": f"orgnr-peppol/{__version__}"})
    deadline = time.monotonic() + TIMEOUT
    body = b""
    with (opener or urllib.request.build_opener()).open(req, timeout=TIMEOUT) as r:
        while chunk := r.read1(65536):
            body += chunk
            if len(body) > MAX_BODY:
                raise LookupFailed("response too large")
            if time.monotonic() > deadline:  # the socket timeout restarts with every packet
                raise LookupFailed("timed out")
        if r.length:  # http.client does not report a connection that closed too early
            raise LookupFailed("incomplete response")
    return body


def _json(raw: bytes) -> dict[str, Any]:
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise LookupFailed("unexpected JSON")
    return doc


def _brreg_search(kind: str, nums: list[str], get: Callable[..., bytes]) -> dict[str, dict[str, Any]]:
    found = {}
    for i in range(0, len(nums), 100):
        q = urllib.parse.urlencode({"organisasjonsnummer": ",".join(nums[i:i + 100]), "size": 100})
        for e in _json(get(f"{BRREG}/{kind}?{q}")).get("_embedded", {}).get(kind, []):
            found[e["organisasjonsnummer"]] = e
    return found


def _brreg_deleted(orgnr: str, get: Callable[..., bytes]) -> dict[str, Any] | None:
    for kind in ("enheter", "underenheter"):
        try:
            return _json(get(f"{BRREG}/{kind}/{orgnr}"))
        except urllib.error.HTTPError as e:
            if e.code not in (404, 410):
                raise
    return None


def companies(orgnrs: list[str], get: Callable[..., bytes] = _get) -> dict[str, dict[str, Any]]:
    """Raw records from Enhetsregisteret, keyed by organisation number.

    Covers main units, sub-units and deleted units (which have `slettedato`).
    Invalid and unknown numbers are left out.
    """
    nums = [n for n in dict.fromkeys(orgnrs) if valid_orgnr(n)]
    try:
        found = _brreg_search("enheter", nums, get)
        found |= _brreg_search("underenheter", [n for n in nums if n not in found], get)
        for n in nums:  # the search leaves deleted units out, so they are fetched one by one
            if n not in found and (e := _brreg_deleted(n, get)):
                found[n] = e
    except NETWORK_ERRORS as err:
        raise LookupFailed(f"Enhetsregisteret: {err}") from err
    return found


def company(orgnr: str, get: Callable[..., bytes] = _get) -> dict[str, Any] | None:
    """The record for one number, or None when it is not in Enhetsregisteret."""
    if not valid_orgnr(orgnr):
        raise ValueError("invalid organisation number")
    return companies([orgnr], get).get(orgnr)


def main_unit(record: dict[str, Any]) -> str | None:
    """The number of the main unit when the record is a sub-unit. Invoices are addressed to the main unit."""
    if (record.get("organisasjonsform") or {}).get("kode") not in SUB_UNIT_FORMS:
        return None
    return record.get("overordnetEnhet")


def sml_name(participant: str) -> str:
    """DNS name of a participant such as "0192:991825827" (Peppol Policy for use of Identifiers 4.4.0, policy 7)."""
    digest = hashlib.sha256(participant.lower().encode()).digest()
    return f"{base64.b32encode(digest).decode().rstrip('=')}.{SCHEME}.{SML_ZONE}"


def parse_naptr(doc: dict[str, Any]) -> str | None:
    """SMP address, None when Peppol's own zone says the name does not exist, LookupFailed on anything else."""
    if doc.get("Status") == 3 and any(a.get("name", "").rstrip(".").lower() == SML_ZONE for a in doc.get("Authority", [])):
        return None
    if doc.get("Status") != 0:
        raise LookupFailed(f"DNS status {doc.get('Status')}")
    for a in doc.get("Answer", []):
        if a.get("type") == 35 and "meta:smp" in a.get("data", "").lower():
            m = re.search(r"!.*?!(https?://[^!]+)!", a["data"])
            if m:
                return m[1].rstrip("/")
    raise LookupFailed("unexpected DNS answer")


def find_smp(orgnr: str, get: Callable[..., bytes] = _get) -> str | None:
    """Base address of the receiver's SMP, or None when the number is not registered in Peppol."""
    q = urllib.parse.urlencode({"name": sml_name(f"0192:{orgnr}"), "type": "NAPTR"})
    errors = []
    for base in DOH:
        try:
            return parse_naptr(_json(get(f"{base}?{q}", "application/dns-json")))
        except (LookupFailed, *NETWORK_ERRORS) as e:
            errors.append(f"{urllib.parse.urlsplit(base).hostname}: {e}")
    raise LookupFailed("; ".join(errors))


def assert_public(url: str) -> None:
    """The SMP address comes from DNS: only HTTPS to public addresses is allowed (SSRF guard).

    Peppol SMP 1.4.0 requires TLS on port 443.
    """
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.port not in (None, 443):
        raise LookupFailed("invalid SMP address")
    for info in socket.getaddrinfo(u.hostname, 443, proto=socket.IPPROTO_TCP):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise LookupFailed("SMP points to a private network")


def accepts_invoice(service_group: str) -> bool:
    """Does an SMP ServiceGroup document list BIS Billing 3.0 invoices?"""
    hrefs = re.findall(r"""href=["']([^"']+)""", service_group)
    return any(BILLING_INVOICE in urllib.parse.unquote(h) for h in hrefs)


def _smp_get(url: str) -> bytes:
    assert_public(url)
    return _get(url, "*/*", _direct)  # ELMA answers 406 to application/xml


def peppol(orgnr: str, get: Callable[..., bytes] = _get, smp_get: Callable[[str], bytes] = _smp_get) -> Peppol:
    """Is the company in Peppol, and can it receive a BIS Billing 3.0 invoice (EHF)?

    Raises ValueError for an invalid number and LookupFailed when there is no certain answer.
    """
    if not valid_orgnr(orgnr):
        raise ValueError("invalid organisation number")
    smp = find_smp(orgnr, get)
    if smp is None:
        return Peppol(False, False)
    pid = urllib.parse.quote(f"{SCHEME}::0192:{orgnr}", safe="")
    try:
        group = smp_get(f"{smp}/{pid}").decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:  # the specified answer when the SMP has no such participant
            return Peppol(True, False, smp)
        raise LookupFailed(f"SMP answered {e.code}") from e
    except NETWORK_ERRORS as e:
        raise LookupFailed(f"SMP: {e}") from e
    if not re.search(r"</(\w+:)?ServiceGroup>", group) or f"0192:{orgnr}" not in urllib.parse.unquote(group):
        raise LookupFailed("unexpected answer from SMP")  # an error page with status 200, or a cut-off document
    return Peppol(True, accepts_invoice(group), smp)
