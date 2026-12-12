import datetime as dt
import json
import pathlib
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_closing_report as b

ROOT = pathlib.Path(__file__).resolve().parents[1]


class ClosingReportBuilderTests(unittest.TestCase):
    def setUp(self):
        self.assets = json.loads((ROOT / "data" / "watchlist.json").read_text())["assets"]

    def test_overnight_run_uses_prior_completed_session(self):
        # A delayed close cron that lands at 1:46 AM ET the next day must still
        # report the previous trading day's close.
        now = dt.datetime(2026, 12, 11, 1, 46, tzinfo=ZoneInfo("America/New_York"))
        self.assertLessEqual(b.latest_completed_market_date(self.assets, now), dt.date(2026, 12, 10))

    def test_unchanged_report_is_not_rewritten(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            tmp = pathlib.Path(tmp)
            report, graphic = tmp / "closing-report.json", tmp / "bell.png"
            orig = (b.REPORT, b.GRAPHIC)
            b.REPORT, b.GRAPHIC = report, graphic
            try:
                b.main()
                first = report.read_text()
                b.main()
                self.assertEqual(report.read_text(), first)
                stale = json.loads(first)
                stale["marketDate"] = "2000-01-03"
                report.write_text(json.dumps(stale))
                b.main()
                self.assertEqual(json.loads(report.read_text())["marketDate"], json.loads(first)["marketDate"])
            finally:
                b.REPORT, b.GRAPHIC = orig


if __name__ == "__main__":
    unittest.main()
