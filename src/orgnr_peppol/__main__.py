"""python -m orgnr_peppol 991825827 [more numbers]"""
import sys

from . import LookupFailed, companies, extract_orgnrs, peppol, valid_orgnr


def main() -> int:
    nums = extract_orgnrs("\n".join(sys.argv[1:]))
    if not nums:
        print("Usage: orgnr-peppol 991825827 [more numbers]", file=sys.stderr)
        return 2
    code = 0
    try:
        known = companies(nums)
    except LookupFailed as e:
        print(f"Brønnøysund lookup failed: {e}", file=sys.stderr)
        return 1
    for n in nums:
        if not valid_orgnr(n):
            print(f"{n}\tinvalid number")
            continue
        try:
            p = peppol(n)
            status = "accepts EHF invoices" if p.accepts_invoice else "in Peppol, but not for invoices" if p.registered else "not in Peppol"
        except LookupFailed as e:
            status, code = f"Peppol lookup failed: {e}", 1
        print(f"{n}\t{known.get(n, {}).get('navn', 'unknown')}\t{status}")
    return code


if __name__ == "__main__":
    sys.exit(main())
