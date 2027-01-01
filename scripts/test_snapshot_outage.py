import contextlib
import datetime as dt
import io
import json
import math
import pathlib
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_closing_report as closing
import update_market_data as market

ROOT = pathlib.Path(__file__).resolve().parents[1]


def http_error(code, retry_after=None):
    phrases = {
        404: "Not Found",
        408: "Request Timeout",
        429: "Too Many Requests",
        500: "Internal Server Error",
        503: "Service Unavailable",
    }
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return urllib.error.HTTPError(
        "https://example.test", code, phrases.get(code, "Error"), headers, io.BytesIO(b"")
    )


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def good_asset(symbol, sector):
    return {
        "symbol": symbol, "name": symbol, "sector": sector, "price": 10.0, "currency": "USD",
        "charts": market.history_charts([(int(market.time.time()) - 86400, 9.0), (int(market.time.time()), 10.0)], []),
        "returns": {"day": 1.0, "week": 2.0, "month": 3.0}, "historySessions": 2, "status": "ok",
    }


class RetryTests(unittest.TestCase):
    def setUp(self):
        market.provider_backoff_exhausted = False

    def test_retries_429_then_succeeds_with_backoff(self):
        responses = [http_error(429), http_error(429), FakeResponse(b'{"ok": true}')]
        sleeps = []
        stderr = io.StringIO()
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=responses), \
             mock.patch.object(market.time, "sleep", side_effect=sleeps.append), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(market.request_json("https://example.test/chart"), {"ok": True})
        self.assertEqual(len(sleeps), 2)
        self.assertGreaterEqual(sleeps[0], 2.0)
        self.assertGreaterEqual(sleeps[1], 4.0)
        self.assertGreater(sleeps[1], sleeps[0])
        logged = stderr.getvalue()
        self.assertIn("HTTP 429", logged)
        self.assertIn("Too Many Requests", logged)
        self.assertIn("https://example.test/chart", logged)
        self.assertIn("retry 1/4", logged)

    def test_logs_final_status_and_gives_up_after_max_attempts(self):
        stderr = io.StringIO()
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=[http_error(429)] * market.MAX_ATTEMPTS) as opened, \
             mock.patch.object(market.time, "sleep") as slept, \
             contextlib.redirect_stderr(stderr):
            with self.assertRaises(urllib.error.HTTPError):
                market.request_json("https://query1.finance.yahoo.com/v8/finance/chart/SKHY")
        self.assertEqual(opened.call_count, market.MAX_ATTEMPTS)
        self.assertEqual(slept.call_count, market.MAX_ATTEMPTS - 1)
        logged = stderr.getvalue()
        self.assertEqual(logged.count("HTTP 429"), market.MAX_ATTEMPTS)
        self.assertIn("Too Many Requests", logged)
        self.assertIn("SKHY", logged)
        self.assertEqual(logged.count("retry "), market.MAX_ATTEMPTS - 1)

    def test_does_not_retry_404_and_logs_status(self):
        stderr = io.StringIO()
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=http_error(404, retry_after="1")) as opened, \
             mock.patch.object(market.time, "sleep") as slept, \
             contextlib.redirect_stderr(stderr):
            with self.assertRaises(urllib.error.HTTPError):
                market.request_json("https://example.test/missing")
        self.assertEqual(opened.call_count, 1)
        slept.assert_not_called()
        logged = stderr.getvalue()
        self.assertIn("HTTP 404", logged)
        self.assertIn("Not Found", logged)
        self.assertIn("https://example.test/missing", logged)
        self.assertNotIn("retry ", logged)

    def test_retries_timeout_and_logs_reason(self):
        stderr = io.StringIO()
        sleeps = []
        timeout = urllib.error.URLError(TimeoutError("The read operation timed out"))
        responses = [timeout, FakeResponse(b'{"ok": true}')]
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=responses), \
             mock.patch.object(market.time, "sleep", side_effect=sleeps.append), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(market.request_json("https://example.test/chart"), {"ok": True})
        self.assertEqual(len(sleeps), 1)
        self.assertGreaterEqual(sleeps[0], 2.0)
        logged = stderr.getvalue()
        self.assertIn("timeout:", logged)
        self.assertIn("The read operation timed out", logged)

    def test_retries_server_error(self):
        sleeps = []
        responses = [http_error(500), FakeResponse(b'{"ok": true}')]
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=responses), \
             mock.patch.object(market.time, "sleep", side_effect=sleeps.append), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(market.request_json("https://example.test"), {"ok": True})
        self.assertEqual(len(sleeps), 1)

    def test_honors_sane_retry_after(self):
        sleeps = []
        responses = [http_error(429, retry_after="7"), FakeResponse(b'{"ok": 1}')]
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=responses), \
             mock.patch.object(market.time, "sleep", side_effect=sleeps.append), \
             mock.patch.object(market.random, "uniform", return_value=0), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(market.request_json("https://example.test"), {"ok": 1})
        self.assertEqual(sleeps, [7.0])

    def test_ignores_unsane_retry_after(self):
        for header in ("600", "soon"):
            sleeps = []
            responses = [http_error(503, retry_after=header), FakeResponse(b'{"ok": true}')]
            with mock.patch.object(market.urllib.request, "urlopen", side_effect=responses), \
                 mock.patch.object(market.time, "sleep", side_effect=sleeps.append), \
                 mock.patch.object(market.random, "uniform", return_value=0), \
                 contextlib.redirect_stderr(io.StringIO()):
                market.request_json("https://example.test")
            self.assertEqual(sleeps, [2.0], header)

    def test_bad_payload_is_logged_and_not_retried(self):
        stderr = io.StringIO()
        with mock.patch.object(market.urllib.request, "urlopen", return_value=FakeResponse(b"<html>nope</html>")) as opened, \
             mock.patch.object(market.time, "sleep") as slept, \
             contextlib.redirect_stderr(stderr):
            with self.assertRaises(json.JSONDecodeError):
                market.request_json("https://example.test/chart")
        self.assertEqual(opened.call_count, 1)
        slept.assert_not_called()
        logged = stderr.getvalue()
        self.assertIn("bad payload", logged)
        self.assertIn("https://example.test/chart", logged)

    def test_bad_chart_payload_names_the_provider_error(self):
        with self.assertRaises(ValueError) as caught:
            market.chart_result({"chart": {"result": None, "error": {"description": "Invalid Crumb"}}})
        self.assertEqual(str(caught.exception), "bad payload: Invalid Crumb")
        self.assertEqual(
            market.describe_fetch_error(caught.exception),
            "bad payload: Invalid Crumb",
        )

    def test_later_fetch_does_not_repeat_backoff_after_provider_gives_up(self):
        sleeps = []
        stderr = io.StringIO()
        failures = [http_error(429)] * (market.MAX_ATTEMPTS + 1)
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=failures), \
             mock.patch.object(market.time, "sleep", side_effect=sleeps.append), \
             contextlib.redirect_stderr(stderr):
            with self.assertRaises(urllib.error.HTTPError):
                market.request_json("https://example.test/first")
            with self.assertRaises(urllib.error.HTTPError):
                market.request_json("https://example.test/second")
        self.assertEqual(len(sleeps), market.MAX_ATTEMPTS - 1)
        logged = stderr.getvalue()
        self.assertIn("HTTP 429", logged)
        self.assertIn("Too Many Requests", logged)
        self.assertIn("provider backoff already exhausted; not retrying", logged)
        self.assertIn("https://example.test/second", logged)

    def test_successful_fetch_clears_provider_backoff(self):
        market.provider_backoff_exhausted = True
        sleeps = []
        responses = [FakeResponse(b'{"ok": true}'), http_error(429), FakeResponse(b'{"ok": true}')]
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=responses), \
             mock.patch.object(market.time, "sleep", side_effect=sleeps.append), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(market.request_json("https://example.test/a"), {"ok": True})
            self.assertFalse(market.provider_backoff_exhausted)
            self.assertEqual(market.request_json("https://example.test/b"), {"ok": True})
        self.assertEqual(len(sleeps), 1)

    def test_success_does_not_log_a_failure(self):
        stderr = io.StringIO()
        with mock.patch.object(market.urllib.request, "urlopen", return_value=FakeResponse(b'{"ok": true}')), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(market.request_json("https://example.test"), {"ok": True})
        self.assertEqual(stderr.getvalue(), "")


class SnapshotGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.output = pathlib.Path(self.tmp.name) / "watchlist.json"
        previous = {
            "generatedAt": "2026-12-18T23:45:23.935788Z",
            "assets": [good_asset(sym, sec) for sym, _, sec, _ in market.ASSETS],
        }
        self.output.write_text(json.dumps(previous, indent=2) + "\n")
        self.before = self.output.read_bytes()
        self.patch_output = mock.patch.object(market, "OUTPUT", self.output)
        self.patch_output.start()
        self.patch_sleep = mock.patch.object(market.time, "sleep")
        self.patch_sleep.start()

    def tearDown(self):
        self.patch_sleep.stop()
        self.patch_output.stop()
        self.tmp.cleanup()

    def run_main(self, failing):
        def fake(symbol, name, sector, provider_symbol):
            if symbol in failing:
                raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
            return good_asset(symbol, sector)

        with mock.patch.object(market, "yahoo_asset", side_effect=fake):
            market.main()

    def test_full_outage_keeps_snapshot_and_closing_report(self):
        report = self.output.parent / "closing-report.json"
        graphic = self.output.parent / "bell.png"
        report.write_text('{"marketDate": "2026-12-18"}\n')
        graphic.write_bytes(b"PNG-LAST-GOOD")
        report_before, graphic_before = report.read_bytes(), graphic.read_bytes()
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as caught:
                self.run_main({sym for sym, *_ in market.ASSETS})
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(self.output.read_bytes(), self.before)
        self.assertEqual(report.read_bytes(), report_before)
        self.assertEqual(graphic.read_bytes(), graphic_before)
        self.assertFalse(self.output.with_name(f".{self.output.name}.tmp").exists())
        logged = stdout.getvalue() + stderr.getvalue()
        self.assertIn("HTTP 429", logged)
        self.assertIn("Too Many Requests", logged)
        self.assertIn(f"{len(market.ASSETS)}/{len(market.ASSETS)}", logged)
        self.assertIn("Keeping last good data/watchlist.json and data/closing-report.json", logged)
        self.assertIn("::error::", stdout.getvalue())

        # Run 50425444362 wrote every asset unavailable, then build_closing_report
        # raised ValueError. The builder must keep the published report and graphic.
        bad = {
            "assets": [
                market.unavailable(sym, name, sec, "HTTP 429 Too Many Requests")
                for sym, name, sec, _ in market.ASSETS
            ]
        }
        bad_path = self.output.parent / "bad-watchlist.json"
        bad_path.write_text(json.dumps(bad))
        builder_err = io.StringIO()
        with mock.patch.object(closing, "WATCHLIST", bad_path), \
             mock.patch.object(closing, "REPORT", report), \
             mock.patch.object(closing, "GRAPHIC", graphic), \
             contextlib.redirect_stderr(builder_err):
            self.assertIsNone(closing.main())
        self.assertEqual(self.output.read_bytes(), self.before)
        self.assertEqual(report.read_bytes(), report_before)
        self.assertEqual(graphic.read_bytes(), graphic_before)
        builder_log = builder_err.getvalue()
        self.assertIn("No completed market session is available", builder_log)
        self.assertIn("Keeping the last good", builder_log)
        self.assertNotIn("Traceback", builder_log)

    def test_half_unavailable_keeps_old_file_and_fails(self):
        failed_count = math.ceil(len(market.ASSETS) * market.OUTAGE_UNAVAILABLE_SHARE)
        half = {sym for sym, *_ in market.ASSETS[:failed_count]}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                self.run_main(half)
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(self.output.read_bytes(), self.before)

    def test_partial_outage_publishes_and_keeps_last_good_for_failed(self):
        below = max(1, math.ceil(len(market.ASSETS) * market.OUTAGE_UNAVAILABLE_SHARE) - 1)
        failed = {sym for sym, *_ in market.ASSETS[: min(3, below)]}
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.run_main(failed)
        data = json.loads(self.output.read_text())
        self.assertNotEqual(data["generatedAt"], "2026-12-18T23:45:23.935788Z")
        self.assertEqual(len(data["assets"]), len(market.ASSETS))
        logged = stdout.getvalue() + stderr.getvalue()
        for item in data["assets"]:
            self.assertEqual(item["status"], "ok")
            self.assertTrue(item["charts"]["month"]["points"])
            if item["symbol"] in failed:
                self.assertTrue(item.get("stale"))
                self.assertIn("HTTP 429", item.get("staleReason", ""))
                self.assertIn(f"{item['symbol']}: quote fetch failed: HTTP 429 Too Many Requests", logged)
                self.assertIn(f"{item['symbol']}: unavailable this run; kept previous good record", logged)
            else:
                self.assertNotIn("stale", item)
        self.assertFalse(self.output.with_name(f".{self.output.name}.tmp").exists())

    def test_partial_failure_without_history_stays_unavailable(self):
        previous = json.loads(self.output.read_text())
        previous["assets"] = [asset for asset in previous["assets"] if asset["symbol"] != "SKHY"]
        self.output.write_text(json.dumps(previous))
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.run_main({"SKHY"})
        data = json.loads(self.output.read_text())
        skhy = next(item for item in data["assets"] if item["symbol"] == "SKHY")
        self.assertEqual(skhy["status"], "unavailable")
        self.assertIn("HTTP 429", skhy["error"])
        self.assertNotIn("stale", skhy)
        self.assertIn("SKHY: quote fetch failed: HTTP 429 Too Many Requests", stderr.getvalue())

    def test_normal_success_writes_fresh_snapshot(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.run_main(set())
        data = json.loads(self.output.read_text())
        self.assertNotEqual(self.output.read_bytes(), self.before)
        self.assertTrue(all(item["status"] == "ok" for item in data["assets"]))
        self.assertFalse(any(item.get("stale") for item in data["assets"]))
        self.assertFalse(self.output.with_name(f".{self.output.name}.tmp").exists())


class ClosingReportOutageTests(unittest.TestCase):
    def test_too_few_eligible_assets_keeps_report_and_graphic(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            watchlist, report, graphic = tmp / "watchlist.json", tmp / "closing-report.json", tmp / "bell.png"
            watchlist.write_text(json.dumps({"assets": [session_asset("AAA")]}))
            report.write_text('{"marketDate": "2026-12-18"}\n')
            graphic.write_bytes(b"PNG-LAST-GOOD")
            before, graphic_before = report.read_bytes(), graphic.read_bytes()
            stderr = io.StringIO()
            with mock.patch.object(closing, "WATCHLIST", watchlist), \
                 mock.patch.object(closing, "REPORT", report), \
                 mock.patch.object(closing, "GRAPHIC", graphic), \
                 contextlib.redirect_stderr(stderr):
                self.assertIsNone(closing.main())
            self.assertEqual(report.read_bytes(), before)
            self.assertEqual(graphic.read_bytes(), graphic_before)
            self.assertIn("At least ten eligible non-crypto assets are required", stderr.getvalue())
            self.assertFalse(report.with_name(f".{report.name}.tmp").exists())

    def test_valid_snapshot_still_writes_the_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            watchlist = tmp / "watchlist.json"
            report = tmp / "closing-report.json"
            graphic = tmp / "bell.png"
            watchlist.write_bytes((ROOT / "data" / "watchlist.json").read_bytes())
            with mock.patch.object(closing, "WATCHLIST", watchlist), \
                 mock.patch.object(closing, "REPORT", report), \
                 mock.patch.object(closing, "GRAPHIC", graphic), \
                 mock.patch.object(closing, "render_graphic") as render, \
                 contextlib.redirect_stdout(io.StringIO()):
                closing.main()
            render.assert_called_once()
            payload = json.loads(report.read_text())
            self.assertRegex(payload["marketDate"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertEqual(len(payload["gainers"]), 5)
            self.assertEqual(len(payload["losers"]), 5)
            self.assertFalse(graphic.exists())


def session_asset(symbol):
    """One eligible non-crypto asset whose last close is the latest completed session."""
    zone = ZoneInfo("America/New_York")
    now = dt.datetime.now(zone)
    through = now.date()
    if now.weekday() < 5 and now.time() < dt.time(16, 0):
        through -= dt.timedelta(days=1)
    while through.weekday() > 4:
        through -= dt.timedelta(days=1)
    prior = through - dt.timedelta(days=1)
    while prior.weekday() > 4:
        prior -= dt.timedelta(days=1)

    def stamp(day):
        return int(dt.datetime(day.year, day.month, day.day, 16, 0, tzinfo=zone).timestamp())

    return {
        "symbol": symbol,
        "name": symbol,
        "sector": "energy",
        "status": "ok",
        "currency": "USD",
        "charts": {"month": {"points": [[stamp(prior), 10.0], [stamp(through), 11.0]]}},
    }


if __name__ == "__main__":
    unittest.main()
