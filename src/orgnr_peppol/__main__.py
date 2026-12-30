"""Command line: orgnr-peppol 991825827 [more numbers]"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import _NUMBER, LookupFailed, __version__, companies, extract_orgnrs, main_unit, peppol, valid_orgnr


def check(orgnr: str, known: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    record = (known or {}).get(orgnr, {})
    row: dict[str, Any] = {
        "orgnr": orgnr, "valid": valid_orgnr(orgnr), "in_register": None if known is None else bool(record),
        "name": record.get("navn"), "deleted": record.get("slettedato"), "main_unit": main_unit(record), "registered": None, "accepts_invoice": None, "smp": None, "error": None}
    if row["valid"]:
        try:
            p = peppol(orgnr)
            row |= {"registered": p.registered, "accepts_invoice": p.accepts_invoice, "smp": p.smp}
        except LookupFailed as e:
            row["error"] = str(e)
    return row


def describe(row: dict[str, Any]) -> str:
    if not row["valid"]:
        return f"{row['orgnr']}\tinvalid number"
    if row["error"]:
        status = f"Peppol lookup failed: {row['error']}"
    elif row["accepts_invoice"]:
        status = "accepts EHF invoices"
    else:
        status = "in Peppol, but not for invoices" if row["registered"] else "not in Peppol"
    if row["deleted"]:
        status += f" (deleted from the register {row['deleted']})"
    elif row["main_unit"] and row["accepts_invoice"] is False:
        status += f" (sub-unit, check the main unit {row['main_unit']})"
    return f"{row['orgnr']}\t{row['name'] or ('not in the register' if row['in_register'] is False else 'name unknown')}\t{status}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="orgnr-peppol", description="Check whether Norwegian companies can receive EHF invoices through Peppol.",
        epilog="Exit code: 0 every lookup got an answer, 1 a lookup failed, 2 wrong usage.")
    parser.add_argument("number", nargs="+", help='organisation number, also as "NO 991 825 827 MVA"')
    parser.add_argument("--json", action="store_true", help="print a JSON array, with null for what is not known")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    text = " ".join(args.number)
    leftover = _NUMBER.sub(lambda m: m[0] if m[1] else " ", text).split()
    if unread := [w for w in leftover if any(c.isdigit() for c in w)]:
        parser.error(f"not a Norwegian organisation number: {' '.join(unread)}")
    nums = extract_orgnrs(text)
    if not nums:
        parser.error("no organisation number found")

    code = 0
    known = None
    try:
        known = companies(nums)
    except LookupFailed as e:
        print(f"Register lookup failed: {e}", file=sys.stderr)
        code = 1
    rows = []
    for n in nums:
        rows.append(check(n, known))
        if rows[-1]["error"]:
            code = 1
        if not args.json:
            print(describe(rows[-1]), flush=True)
    if args.json:
        print(json.dumps(rows, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
