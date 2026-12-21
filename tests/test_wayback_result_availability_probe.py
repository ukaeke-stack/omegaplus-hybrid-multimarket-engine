import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "wayback_result_availability_probe.py"
SPEC = importlib.util.spec_from_file_location("wayback_result_availability_probe", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)
page_contains_result = MODULE.page_contains_result


class WaybackEvidenceProbeTests(unittest.TestCase):
    def test_result_page_requires_both_teams_and_score(self):
        page = b"<html><body>Arsenal 2 - 1 Chelsea</body></html>"
        self.assertTrue(page_contains_result(page, "Arsenal", "Chelsea", "2-1"))
        self.assertFalse(page_contains_result(page, "Arsenal", "Liverpool", "2-1"))
        self.assertFalse(page_contains_result(page, "Arsenal", "Chelsea", "3-1"))

    def test_result_page_decodes_html_entities(self):
        page = b"<html><body>ARSENAL 2 &#45; 1 CHELSEA</body></html>"
        self.assertTrue(page_contains_result(page, "Arsenal", "Chelsea", "2-1"))


if __name__ == "__main__":
    unittest.main()
