"""Known answers from the live registries. Needs network, so the ordinary test run leaves this file out.

    python -m unittest tests/live.py
"""
import unittest
from unittest import mock

import orgnr_peppol as op

DIGDIR = "991825827"  # the agency that runs the Norwegian receiver register (ELMA)
DIGDIR_SUB_UNIT = "974720760"
DELETED = "980190625"  # left the register in 2024
NEVER_USED = "100000008"  # correct check digit, but Norwegian numbers start with 8 or 9


class Live(unittest.TestCase):
    def test_register(self):
        found = op.companies([DIGDIR, DIGDIR_SUB_UNIT, DELETED, NEVER_USED])
        self.assertEqual(set(found), {DIGDIR, DIGDIR_SUB_UNIT, DELETED})
        self.assertTrue(found[DIGDIR]["navn"])
        self.assertIsNone(op.main_unit(found[DIGDIR]))
        self.assertEqual(op.main_unit(found[DIGDIR_SUB_UNIT]), DIGDIR)
        self.assertTrue(found[DELETED]["slettedato"])

    def test_peppol(self):
        for resolver in op.DOH:  # each one alone, or the second would hide that the first has stopped working
            with self.subTest(resolver), mock.patch.object(op, "DOH", (resolver,)):
                yes = op.peppol(DIGDIR)
                self.assertTrue(yes.registered and yes.accepts_invoice, yes)
                self.assertEqual(op.peppol(NEVER_USED), op.Peppol(False, False))


if __name__ == "__main__":
    unittest.main()
