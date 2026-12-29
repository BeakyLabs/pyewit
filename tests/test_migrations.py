"""Deployment boundary for the migration fixtures."""

import unittest
from pathlib import Path

from process import check_migrations


class MigrationBundle(unittest.TestCase):
    def test_only_supported_scripts(self):
        root = Path("internal/platform")
        baseline = b"".join(p.read_bytes() for p in (root / "sql").glob("001_*.sql"))
        check_migrations(baseline)
        with self.assertRaises(RuntimeError):
            check_migrations(b"")
        for extra in [
            b"upgrade_probe_tenant",
            *(p.read_bytes() for p in (root / "testdata/preview").glob("*.sql")),
        ]:
            with self.assertRaises(RuntimeError):
                check_migrations(baseline + extra)
