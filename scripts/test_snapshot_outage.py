import io
import json
import pathlib
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import update_market_data as m


def http_error(code, retry_after=None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("https://example.test", code, "err", headers, io.BytesIO(b""))


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def good_asset(symbol, sector):
    return {
        "symbol": symbol, "name": symbol, "sector": sector, "price": 10.0, "currency": "USD",
        "charts": m.history_charts([(int(m.time.time()) - 86400, 9.0), (int(m.time.time()), 10.0)], []),
        "returns": {"day": 1.0, "week": 2.0, "month": 3.0}, "historySessions": 2, "status": "ok",
    }


class RetryTests(unittest.TestCase):
    def test_retries_429_then_succeeds_with_backoff(self):
        responses = [http_error(429), http_error(429), FakeResponse(b'{"ok": true}')]
        sleeps = []
        with mock.patch.object(m.urllib.request, "urlopen", side_effect=responses), \
             mock.patch.object(m.time, "sleep", side_effect=sleeps.append):
            self.assertEqual(m.request_json("https://example.test"), {"ok": True})
        self.assertEqual(len(sleeps), 2)
        self.assertGreaterEqual(sleeps[0], 2.0)
        self.assertGreaterEqual(sleeps[1], 4.0)
        self.assertGreater(sleeps[1], sleeps[0])

    def test_gives_up_after_max_attempts(self):
        with mock.patch.object(m.urllib.request, "urlopen", side_effect=[http_error(429)] * m.MAX_ATTEMPTS) as opened, \
             mock.patch.object(m.time, "sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                m.request_json("https://example.test")
        self.assertEqual(opened.call_count, m.MAX_ATTEMPTS)

    def test_does_not_retry_404(self):
        with mock.patch.object(m.urllib.request, "urlopen", side_effect=http_error(404)) as opened, \
             mock.patch.object(m.time, "sleep") as slept:
            with self.assertRaises(urllib.error.HTTPError):
                m.request_json("https://example.test")
        self.assertEqual(opened.call_count, 1)
        slept.assert_not_called()


class SnapshotGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.output = pathlib.Path(self.tmp.name) / "watchlist.json"
        previous = {
            "generatedAt": "2026-12-15T14:59:43.974254Z",
            "assets": [good_asset(sym, sec) for sym, _, sec, _ in m.ASSETS],
        }
        self.output.write_text(json.dumps(previous, indent=2) + "\n")
        self.before = self.output.read_bytes()
        self.patch_output = mock.patch.object(m, "OUTPUT", self.output)
        self.patch_output.start()
        self.patch_sleep = mock.patch.object(m.time, "sleep")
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
        with mock.patch.object(m, "yahoo_asset", side_effect=fake):
            m.main()

    def test_full_429_keeps_old_file_and_fails(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_main({sym for sym, *_ in m.ASSETS})
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(self.output.read_bytes(), self.before)

    def test_half_unavailable_keeps_old_file_and_fails(self):
        half = {sym for sym, *_ in m.ASSETS[: len(m.ASSETS) // 2]}
        with self.assertRaises(SystemExit):
            self.run_main(half)
        self.assertEqual(self.output.read_bytes(), self.before)

    def test_partial_outage_publishes_and_keeps_last_good_for_failed(self):
        failed = {sym for sym, *_ in m.ASSETS[:3]}
        self.run_main(failed)
        data = json.loads(self.output.read_text())
        self.assertNotEqual(data["generatedAt"], "2026-12-15T14:59:43.974254Z")
        self.assertEqual(len(data["assets"]), len(m.ASSETS))
        for item in data["assets"]:
            self.assertEqual(item["status"], "ok")
            self.assertTrue(item["charts"]["month"]["points"])
            if item["symbol"] in failed:
                self.assertTrue(item.get("stale"))

    def test_normal_success_writes_fresh_snapshot(self):
        self.run_main(set())
        data = json.loads(self.output.read_text())
        self.assertNotEqual(self.output.read_bytes(), self.before)
        self.assertTrue(all(item["status"] == "ok" for item in data["assets"]))
        self.assertFalse(any(item.get("stale") for item in data["assets"]))


if __name__ == "__main__":
    unittest.main()
