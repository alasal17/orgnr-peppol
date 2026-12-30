import contextlib
import io
import json
import socket
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock
from urllib.parse import quote

import orgnr_peppol as op
from orgnr_peppol import LookupFailed, Peppol, companies, company, extract_orgnrs, main_unit, peppol, valid_orgnr
from orgnr_peppol.__main__ import main

N, SUB, GONE = "991825827", "123456785", "100000008"
NXDOMAIN = {"Status": 3, "Authority": [{"name": op.SML_ZONE + ".", "type": 6}]}
FOUND = {"Status": 0, "Answer": [{"type": 35, "data": '100 10 "U" "Meta:SMP" "!.*!https://smp.example/!" .'}]}


def dns(doc):
    return lambda url, accept="": json.dumps(doc).encode()


def group(doctype=op.BILLING_INVOICE + "2.1", orgnr=N):
    pid = quote(f"iso6523-actorid-upis::0192:{orgnr}", safe="")
    return (f'<?xml version="1.0"?><s:ServiceGroup><ParticipantIdentifier>0192:{orgnr}</ParticipantIdentifier>'
            f'<s:ServiceMetadataReference href="https://smp.example/{pid}/services/busdox-docid-qns%3A%3A{quote(doctype, safe="")}"/>'
            "</s:ServiceGroup>").encode()


def raises(error):
    def f(*args):
        raise error
    return f


def http_error(code):
    return urllib.error.HTTPError("https://x", code, "", {}, None)


class Numbers(unittest.TestCase):
    def test_check_digit(self):
        for good in (N, "923609016", "974760673"):
            self.assertTrue(valid_orgnr(good))
        for bad in ("991825828", "99182582", "", None, "99182582７", N + "\n", "100000300"):
            self.assertFalse(valid_orgnr(bad), bad)

    def test_extract(self):
        self.assertEqual(extract_orgnrs("NO 991 825 827 MVA; 4799182582712; 991825827; 123456789"), [N, "123456789"])
        self.assertEqual(extract_orgnrs("Firma AS 991825827, NO923609016MVA"), [N, "923609016"])

    def test_foreign_vat_numbers_are_not_norwegian(self):
        for text in ("DE991825827", "DE 991 825 827", "GB991825827", "NL991825827B01", "CHE-991.825.827", "FR12 991825827"):
            self.assertEqual(extract_orgnrs(text), [], text)


class Register(unittest.TestCase):
    def get(self, url):
        if url.endswith(f"/enheter/{GONE}"):
            return json.dumps({"organisasjonsnummer": GONE, "slettedato": "2026-01-01"}).encode()
        if "?" not in url:
            raise http_error(404)
        kind, n = ("enheter", N) if "/enheter?" in url else ("underenheter", SUB)
        unit = {"organisasjonsnummer": n, "overordnetEnhet": N, "organisasjonsform": {"kode": "AS" if n == N else "BEDR"}}
        return json.dumps({"_embedded": {kind: [unit]}} if n in url else {}).encode()

    def test_main_sub_deleted_and_unknown_units(self):
        found = companies([N, SUB, GONE, "974760673", "123"], self.get)
        self.assertEqual(sorted(found), sorted([N, SUB, GONE]))
        self.assertIsNone(main_unit(found[N]))
        self.assertEqual(main_unit(found[SUB]), N)
        self.assertIsNone(company("974760673", self.get))

    def test_failure_is_not_unknown(self):
        for get in (raises(OSError("down")), raises(http_error(500)), lambda *a: b"<html>", lambda *a: b"[]"):
            with self.assertRaises(LookupFailed):
                companies([N], get)

    def test_invalid_number(self):
        with self.assertRaises(ValueError):
            company("123")


class Lookup(unittest.TestCase):
    def test_dns_name_matches_the_example_in_the_peppol_policy(self):
        for participant in ("0088:123abc", "0088:123ABC"):
            self.assertTrue(op.sml_name(participant).startswith(
                "Y7DZFXAF3D4CJZ4KCGRXTEC6TWVCGA4KY7ZWA5BOIF6MSWD4TDRQ.iso6523-actorid-upis."))

    def test_naptr_with_and_without_quotes(self):
        for data in ('100 10 "U" "Meta:SMP" "!.*!https://a.no/!" .', "100 10 U Meta:SMP !^.*$!https://a.no! ."):
            self.assertEqual(op.parse_naptr({"Status": 0, "Answer": [{"type": 35, "data": data}]}), "https://a.no")

    def test_only_peppols_own_zone_can_say_not_registered(self):
        self.assertEqual(peppol(N, dns(NXDOMAIN)), Peppol(False, False))
        for doc in ({"Status": 3}, {"Status": 3, "Authority": [{"name": "org.", "type": 6}]}, {"Status": 2}, {"Status": 0}, []):
            with self.assertRaises(LookupFailed):
                peppol(N, dns(doc))

    def test_second_resolver_is_used(self):
        def get(url, accept):
            if "cloudflare" in url:
                raise OSError("down")
            return json.dumps(FOUND).encode()
        self.assertEqual(op.find_smp(N, get), "https://smp.example")

    def test_accepts_invoice(self):
        self.assertEqual(peppol(N, dns(FOUND), lambda u: group()), Peppol(True, True, "https://smp.example"))
        self.assertTrue(peppol(N, dns(FOUND), lambda u: group().replace(b'"', b"'")).accepts_invoice)
        reminder = op.BILLING_INVOICE[:-2] + "#conformant#urn:fdc:anskaffelser.no:2019:ehf:reminder:3.0::2.2"
        for other in (reminder, op.BILLING_INVOICE.replace("Invoice", "CreditNote") + "2.1"):
            self.assertEqual(peppol(N, dns(FOUND), lambda u, other=other: group(other)), Peppol(True, False, "https://smp.example"))

    def test_404_from_the_smp_is_an_answer(self):
        self.assertEqual(peppol(N, dns(FOUND), raises(http_error(404))), Peppol(True, False, "https://smp.example"))

    def test_smp_failure_is_never_a_no(self):
        for smp_get in (raises(OSError("down")), raises(http_error(500)), raises(http_error(302)), raises(TimeoutError()),
                        lambda u: b"<html>Maintenance</html>", lambda u: group()[:-20], lambda u: group(orgnr="923609016")):
            with self.assertRaises(LookupFailed):
                peppol(N, dns(FOUND), smp_get)

    def test_only_public_https_addresses(self):
        for u in ("https://127.0.0.1/", "https://169.254.169.254/", "https://[::1]/", "https://[::ffff:10.0.0.1]/",
                  "http://1.1.1.1/", "file:///etc/passwd", "https://1.1.1.1:8080/"):
            with self.assertRaises(LookupFailed, msg=u):
                op.assert_public(u)
        bad_port = {"Status": 0, "Answer": [{"type": 35, "data": "U Meta:SMP !.*!https://a.no:x!"}]}
        with self.assertRaises(LookupFailed):
            peppol(N, dns(bad_port))


class Transport(unittest.TestCase):
    def fetch(self, *parts, pause=0.0):
        """Serve raw bytes once from a local socket and read them with the real HTTP code."""
        done = threading.Event()

        def serve():
            conn, _ = server.accept()
            with conn, contextlib.suppress(OSError):
                conn.recv(65536)
                for p in parts:
                    conn.sendall(p)
                    done.wait(pause)

        with socket.create_server(("127.0.0.1", 0)) as server:
            thread = threading.Thread(target=serve)
            thread.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), op._NoRedirect)
                return op._get(f"http://127.0.0.1:{server.getsockname()[1]}/", opener=opener)
            finally:
                done.set()
                thread.join()

    def test_complete_responses(self):
        self.assertEqual(self.fetch(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"), b"ok")
        self.assertEqual(self.fetch(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n"), b"ok")

    def test_cut_off_response(self):
        with self.assertRaises(LookupFailed):
            self.fetch(b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\nok")
        with self.assertRaises(op.NETWORK_ERRORS):
            self.fetch(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n9\r\nok")

    def test_slow_response_has_a_total_limit(self):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n"
        with mock.patch.object(op, "TIMEOUT", 0.3), self.assertRaisesRegex(LookupFailed, "timed out"):
            self.fetch(head, *[b"x"] * 50, pause=0.05)

    def test_redirects_are_not_followed(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.fetch(b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n")
        e.exception.close()


class CommandLine(unittest.TestCase):
    def run_cli(self, *argv, register=None, answer=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("orgnr_peppol.__main__.companies", register or (lambda n: {N: {"navn": "TEST AS"}})), \
                mock.patch("orgnr_peppol.__main__.peppol", answer or (lambda n: Peppol(True, True, "https://a.no"))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_text(self):
        self.assertEqual(self.run_cli("991", "825", "827", "123456789")[:2],
                         (0, f"{N}\tTEST AS\taccepts EHF invoices\n123456789\tinvalid number\n"))

    def test_json_uses_null_for_unknown(self):
        code, out, _ = self.run_cli("--json", N, register=raises(LookupFailed("down")), answer=raises(LookupFailed("down")))
        row = json.loads(out)[0]
        self.assertEqual(code, 1)
        self.assertEqual((row["in_register"], row["registered"], row["accepts_invoice"], row["error"]), (None, None, None, "down"))

    def test_register_failure_does_not_hide_peppol(self):
        code, out, err = self.run_cli(N, register=raises(LookupFailed("down")))
        self.assertEqual((code, out), (1, f"{N}\tname unknown\taccepts EHF invoices\n"))
        self.assertIn("down", err)

    def test_sub_unit_points_to_the_main_unit(self):
        unit = {"navn": "TEST AS AVD OSLO", "organisasjonsform": {"kode": "BEDR"}, "overordnetEnhet": N}
        out = self.run_cli(SUB, register=lambda n: {SUB: unit}, answer=lambda n: Peppol(False, False))[1]
        self.assertEqual(out, f"{SUB}\tTEST AS AVD OSLO\tnot in Peppol (sub-unit, check the main unit {N})\n")

    def test_unreadable_input_is_reported(self):
        for argv in ((N, "1234"), ("DE991825827",), ("hello",), ()):
            self.assertEqual(self.run_cli(*argv)[0], 2, argv)


if __name__ == "__main__":
    unittest.main()
