"""テスト: 国外地震の取り込み (取得と失敗分離)。

Node 版 aegis-lib-foreign の tests/source.test.ts の鏡像。
取得1回分 (_request_json) を差し替えて検証する。作法の固定:
- 4xx は即失敗、5xx はリトライ (fetch_json_with_retry)
- BMKG / CWA は複数フィードの片方が失敗・形式変更でも、健全な
  片方の分を取り込む。全滅時のみ例外 (判断記録 37 の扱いを含む)
"""

import unittest
from datetime import datetime, timezone

import _bootstrap  # noqa: F401
from aegis_lib_foreign import (
    BMKG_LATEST_URL,
    BMKG_RECENT_URL,
    CWA_DATASET_FELT,
    CWA_DATASET_SMALL,
    HttpError,
    build_emsc_url,
    fetch_bmkg_quakes,
    fetch_cwa_quakes,
    fetch_usgs_quakes,
)

USGS_FEED = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "id": "us-test-1",
            "properties": {
                "mag": 5.4,
                "place": "Kuril Islands",
                "time": 1795868106000,
                "updated": 1795868706000,
                "tsunami": 0,
                "type": "earthquake",
            },
            "geometry": {"type": "Point", "coordinates": [156.0, 50.5, 40]},
        }
    ],
}

BMKG_ENTRY = {
    "Tanggal": "28 Nov 2026",
    "Jam": "15:30:40 WIB",
    "DateTime": "2026-11-28T08:30:40+00:00",
    "Coordinates": "-2.50,118.00",
    "Lintang": "2.50 LS",
    "Bujur": "118.00 BT",
    "Magnitude": "5.6",
    "Kedalaman": "10 km",
    "Wilayah": "Pusat gempa berada di laut, Sulawesi",
    "Potensi": "Tidak berpotensi tsunami",
    "Dirasakan": "-",
}

CWA_ENTRY = {
    "EarthquakeNo": 999001,
    "IssueTime": "2026-11-26T17:27:23+08:00",
    "EarthquakeInfo": {
        "OriginTime": "2026-11-26T17:24:53+08:00",
        "FocalDepth": 10,
        "Epicenter": {
            "Location": "花蓮縣政府東方海域",
            "EpicenterLatitude": 24.1,
            "EpicenterLongitude": 121.9,
        },
        "EarthquakeMagnitude": {"MagnitudeValue": 4.8},
    },
    "Intensity": {
        "ShakingArea": [
            {
                "CountyName": "花蓮縣",
                "AreaIntensity": "2級",
                "EqStation": [
                    {
                        "StationName": "和平",
                        "SeismicIntensity": "2級",
                        "StationLatitude": 24.309,
                        "StationLongitude": 121.749,
                    }
                ],
            }
        ]
    },
}


def make_request(handler):
    """handler(url) -> ("ok", body) | ("http", status) | ("network",) を
    _request_json 互換の関数に変える。呼び出し記録も返す。"""
    seen = []

    def request(url, headers, timeout_s):
        seen.append({"url": url, "headers": headers})
        r = handler(url)
        if r[0] == "network":
            raise TypeError("fetch failed")
        if r[0] == "http":
            raise HttpError(r[1], url)
        return r[1]

    return request, seen


class BuildEmscUrlTest(unittest.TestCase):
    def test_直近24時間_m45以上_jsonの窓で組み立てる(self):
        url = build_emsc_url(datetime(2026, 11, 29, 0, 0, 0, tzinfo=timezone.utc))
        self.assertTrue(url.startswith("https://www.seismicportal.eu/fdsnws/event/1/query?"))
        self.assertIn("format=json", url)
        self.assertIn("starttime=2026-11-28T00%3A00%3A00.000Z", url)
        self.assertIn("endtime=2026-11-29T00%3A00%3A00.000Z", url)
        self.assertIn("minmagnitude=4.5", url)


class FetchUsgsQuakesTest(unittest.TestCase):
    def test_フィードを取得して変換する(self):
        request, seen = make_request(lambda url: ("ok", USGS_FEED))
        drafts = fetch_usgs_quakes(_request=request)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].telegram_id, "us-test-1")
        self.assertEqual(len(seen), 1)

    def test_4xxはリトライせず即失敗する(self):
        request, seen = make_request(lambda url: ("http", 404))
        with self.assertRaises(HttpError) as ctx:
            fetch_usgs_quakes(_request=request)
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(len(seen), 1)

    def test_5xxはリトライして復旧すれば取り込む(self):
        calls = {"n": 0}

        def handler(url):
            calls["n"] += 1
            return ("http", 503) if calls["n"] == 1 else ("ok", USGS_FEED)

        request, _seen = make_request(handler)
        drafts = fetch_usgs_quakes(_request=request)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(calls["n"], 2)


class FetchBmkgQuakesTest(unittest.TestCase):
    def test_片方のフィードが失敗しても健全な片方を取り込む(self):
        def handler(url):
            if url == BMKG_RECENT_URL:
                return ("http", 404)
            return ("ok", {"Infogempa": {"gempa": BMKG_ENTRY}})

        request, seen = make_request(handler)
        drafts = fetch_bmkg_quakes(_request=request)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].magnitude, 5.6)
        self.assertTrue(any(r["url"] == BMKG_LATEST_URL for r in seen))

    def test_片方のフィードが形式変更でも健全な片方を取り込む(self):
        def handler(url):
            if url == BMKG_RECENT_URL:
                return ("ok", {"broken": True})
            return ("ok", {"Infogempa": {"gempa": [BMKG_ENTRY]}})

        request, _seen = make_request(handler)
        drafts = fetch_bmkg_quakes(_request=request)
        self.assertEqual(len(drafts), 1)

    def test_両方のフィードが失敗したら例外にする(self):
        request, _seen = make_request(lambda url: ("http", 404))
        with self.assertRaises(HttpError):
            fetch_bmkg_quakes(_request=request)


class FetchCwaQuakesTest(unittest.TestCase):
    def test_授權碼はヘッダーで送り_urlには含めない(self):
        def handler(url):
            if CWA_DATASET_FELT in url:
                return ("ok", {"records": {"Earthquake": [CWA_ENTRY]}})
            return ("ok", {"records": {"Earthquake": []}})

        request, seen = make_request(handler)
        drafts = fetch_cwa_quakes("secret-key-for-test", _request=request)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].telegram_id, "cwa:999001")
        for r in seen:
            self.assertEqual(r["headers"].get("Authorization"), "secret-key-for-test")
            self.assertNotIn("secret-key-for-test", r["url"])

    def test_片方のデータセットが形式変更でも健全な片方を取り込む(self):
        def handler(url):
            if CWA_DATASET_SMALL in url:
                return ("ok", {"success": False})
            return ("ok", {"records": {"Earthquake": [CWA_ENTRY]}})

        request, _seen = make_request(handler)
        drafts = fetch_cwa_quakes("k", _request=request)
        self.assertEqual(len(drafts), 1)

    def test_両方のデータセットが失敗したら例外にする(self):
        request, _seen = make_request(lambda url: ("http", 404))
        with self.assertRaises(HttpError):
            fetch_cwa_quakes("k", _request=request)


if __name__ == "__main__":
    unittest.main()
