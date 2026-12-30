import json
import unittest
import urllib.error

from orgnr_peppol import LookupFailed, Peppol, companies, extract_orgnrs, parse_naptr, peppol, valid_orgnr
from orgnr_peppol import BILLING_MARK, INVOICE_MARK, assert_public

N = "991825827"


def dns(answer=True):
    d = {"Status": 0, "Answer": [{"type": 35, "data": '100 10 "U" "Meta:SMP" "!^.*$!https://smp.example!" .'}]} if answer else {"Status": 3}
    return lambda url, accept="": json.dumps(d).encode()


class T(unittest.TestCase):
    def test_check_digit(self):
        self.assertTrue(valid_orgnr(N))
        for bad in ("991825828", "99182582", "", None, "99182582７"):
            self.assertFalse(valid_orgnr(bad))

    def test_extract(self):
        self.assertEqual(extract_orgnrs("NO 991 825 827 MVA; 4799182582712; 991825827; 123456789"), [N, "123456789"])

    def test_not_registered(self):
        self.assertEqual(peppol(N, dns(False)), Peppol(False, False))

    def test_accepts_invoice(self):
        ok = f'<a href="https://x/{INVOICE_MARK}{BILLING_MARK}"/>'.encode()
        self.assertTrue(peppol(N, dns(), lambda u: ok).accepts_invoice)
        self.assertFalse(peppol(N, dns(), lambda u: b"<a/>").accepts_invoice)

    def test_failure_is_never_a_no(self):
        def down(*a):
            raise OSError("down")
        with self.assertRaises(LookupFailed):
            peppol(N, down)
        with self.assertRaises(LookupFailed):
            companies([N], down)
        with self.assertRaises(LookupFailed):
            parse_naptr({"Status": 2})

        def smp(code):
            def f(u):
                raise urllib.error.HTTPError(u, code, "", {}, None)
            return f
        self.assertEqual(peppol(N, dns(), smp(404)).registered, True)
        with self.assertRaises(LookupFailed):
            peppol(N, dns(), smp(500))

    def test_private_smp_is_blocked(self):
        for u in ("http://127.0.0.1/", "http://169.254.169.254/", "file:///etc/passwd", "http://127.0.0.1:8080/"):
            with self.assertRaises(LookupFailed):
                assert_public(u)


if __name__ == "__main__":
    unittest.main()
