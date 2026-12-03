"""テスト: 国外地震の変換 (USGS / EMSC / BMKG / CWA)。

Node 版 aegis-lib-foreign の tests/convert.test.ts の鏡像。
同じ入力・同じ期待値で固定する (言語間契約は test_contract.py)。
フィクスチャ (cwa-felt.json / cwa-small.json) は 2026-11-28 に
実 API から取得した実レスポンスそのもの。
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_foreign import (
    FOREIGN_REGIONS,
    cwa_intensity_to_scale,
    foreign_region_for,
    parse_bmkg_coord,
    parse_bmkg_quakes,
    parse_cwa_quakes,
    parse_emsc_quakes,
    parse_usgs_quakes,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def usgs_feature(overrides=None, coords=(158.0792, 53.7187, 188.422)):
    """USGS フィードの実形 (2026-11-28 のカムチャツカ M6.7 を再現)。"""
    props = {
        "mag": 6.7,
        "place": "62 km NNW of Yelizovo, Russia",
        "time": 1795868106000,  # 2026-11-28T12:15:06.000Z
        "updated": 1795868706000,  # 2026-11-28T12:25:06.000Z
        "tsunami": 0,
        "magType": "mww",
        "type": "earthquake",
    }
    props.update(overrides or {})
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "us6000ue3p",
                "properties": props,
                "geometry": {"type": "Point", "coordinates": list(coords)},
            }
        ],
    }


class ForeignRegionForTest(unittest.TestCase):
    def test_4地域の範囲内を判定し_範囲外は_none(self):
        self.assertEqual(foreign_region_for(53.7, 158.1).name, "kuril")
        self.assertEqual(foreign_region_for(23.5, 120.9).name, "taiwan")
        self.assertEqual(foreign_region_for(13.5, 122.0).name, "philippines")
        self.assertEqual(foreign_region_for(-2.5, 118.0).name, "indonesia")
        # 🇨🇱 チリや日本の本土は対象外
        self.assertIsNone(foreign_region_for(-18.9, -70.3))
        self.assertIsNone(foreign_region_for(35.6, 139.7))
        self.assertIsNone(foreign_region_for(None, 140))
        self.assertEqual(len(FOREIGN_REGIONS), 4)


class StructureGuardsTest(unittest.TestCase):
    def test_構造のない応答は形式変更として例外になる(self):
        # 判断記録 37: features / gempa の無い応答は例外
        for bad in (None, {}, {"features": {}}):
            with self.assertRaises(ValueError):
                parse_usgs_quakes(bad)
        for bad in (None, {}):
            with self.assertRaises(ValueError):
                parse_emsc_quakes(bad)
        for bad in (None, {}, {"Infogempa": {}}, {"Infogempa": {"gempa": "broken"}}):
            with self.assertRaises(ValueError):
                parse_bmkg_quakes(bad)
        # 📌 構造のある空応答は正当な0件
        self.assertEqual(parse_usgs_quakes({"features": []}), [])
        self.assertEqual(parse_emsc_quakes({"features": []}), [])
        self.assertEqual(parse_bmkg_quakes({"Infogempa": {"gempa": []}}), [])


class ParseUsgsQuakesTest(unittest.TestCase):
    def test_カムチャツカ_m67が_foreignな地震イベントになる(self):
        drafts = parse_usgs_quakes(usgs_feature())
        self.assertEqual(len(drafts), 1)
        d = drafts[0]
        self.assertEqual(d.kind, "quake")
        self.assertTrue(d.foreign)
        self.assertEqual(d.issue_type, "Foreign")
        self.assertEqual(d.telegram_id, "us6000ue3p")
        self.assertEqual(d.magnitude, 6.7)
        self.assertEqual(d.depth_km, 188.422)
        self.assertEqual(d.hypocenter, "62 km NNW of Yelizovo, Russia")
        self.assertEqual(d.max_scale, -1)
        self.assertEqual(d.points, [])
        # 🕐 発生時刻は JST 表記になり、キーは P2P Foreign と同じ規則
        self.assertEqual(d.time, "2026/11/28 21:15:06")
        self.assertEqual(d.origin_time, "2026/11/28 21:15:06")
        self.assertEqual(d.key, "551:2026/11/28 21:15:06|@53.7,158.1")
        self.assertEqual(d.tsunami_kind, "None")

    def test_八重山の地震は_p2pと同じキーになる(self):
        drafts = parse_usgs_quakes(
            usgs_feature({"mag": 5.0, "place": "Yaeyama Islands, Japan region"}, [123.0, 24.47, 30])
        )
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].key, "551:2026/11/28 21:15:06|@24.5,123.0")

    def test_津波フラグ1は_warningになる(self):
        drafts = parse_usgs_quakes(usgs_feature({"tsunami": 1}))
        self.assertEqual(drafts[0].tsunami_kind, "Warning")

    def test_フィリピン範囲の_m54は取り込み_範囲外のチリ_m6は落とす(self):
        ph = parse_usgs_quakes(usgs_feature({"mag": 5.4, "place": "Mindanao, Philippines"}, [122.0, 13.5, 40]))
        self.assertEqual(len(ph), 1)
        chile = parse_usgs_quakes(
            usgs_feature({"mag": 6.0, "place": "near the coast of northern Chile"}, [-70.3, -18.9, 80])
        )
        self.assertEqual(len(chile), 0)

    def test_地域の下限未満は落とす(self):
        self.assertEqual(len(parse_usgs_quakes(usgs_feature({"mag": 4.8}))), 0)
        taiwan_low = parse_usgs_quakes(usgs_feature({"mag": 4.4, "place": "Taiwan"}, [120.9, 23.5, 20]))
        self.assertEqual(len(taiwan_low), 0)
        taiwan_ok = parse_usgs_quakes(usgs_feature({"mag": 4.5, "place": "Taiwan"}, [120.9, 23.5, 20]))
        self.assertEqual(len(taiwan_ok), 1)


class ParseEmscQuakesTest(unittest.TestCase):
    def test_台湾の地震が変換される(self):
        data = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": "20261128_0000123",
                    "properties": {
                        "unid": "20261128_0000123",
                        "mag": 5.2,
                        "magtype": "ml",
                        "lat": 23.5,
                        "lon": 120.9,
                        "depth": 18,
                        "time": "2026-11-28T03:00:00.000Z",
                        "flynn_region": "TAIWAN",
                        "auth": "CWB",
                    },
                    "geometry": {"type": "Point", "coordinates": [120.9, 23.5, 18]},
                }
            ],
        }
        drafts = parse_emsc_quakes(data)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].telegram_id, "20261128_0000123")
        self.assertEqual(drafts[0].hypocenter, "TAIWAN")
        self.assertEqual(drafts[0].time, "2026/11/28 12:00:00")
        self.assertEqual(drafts[0].key, "551:2026/11/28 12:00:00|@23.5,120.9")
        self.assertEqual(drafts[0].tsunami_kind, "Unknown")


BASE_BMKG_ENTRY = {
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
    "Shakemap": "20261128153040.mmi.jpg",
}


class ParseBmkgQuakesTest(unittest.TestCase):
    def test_配列の_m56が変換され_座標の_lsは南緯になる(self):
        drafts = parse_bmkg_quakes({"Infogempa": {"gempa": [BASE_BMKG_ENTRY]}})
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].lat, -2.5)
        self.assertEqual(drafts[0].lon, 118.0)
        self.assertEqual(drafts[0].magnitude, 5.6)
        self.assertEqual(drafts[0].depth_km, 10)
        self.assertEqual(drafts[0].tsunami_kind, "None")
        self.assertTrue(drafts[0].telegram_id.startswith("bmkg:"))
        # 📌 Potensi は tsunami_text へ、Dirasakan の "-" (報告なしの
        # プレースホルダ) は felt_text に残さない
        self.assertEqual(drafts[0].tsunami_text, BASE_BMKG_ENTRY["Potensi"])
        self.assertIsNone(drafts[0].felt_text)

    def test_単一オブジェクトも変換でき_津波可能性ありが_warningになる(self):
        entry = {**BASE_BMKG_ENTRY, "Potensi": "Berpotensi TSUNAMI untuk diteruskan"}
        drafts = parse_bmkg_quakes({"Infogempa": {"gempa": entry}})
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].tsunami_kind, "Warning")
        self.assertEqual(drafts[0].tsunami_text, entry["Potensi"])

    def test_potensiと_dirasakanが両方あれば分かれる(self):
        entry = {
            **BASE_BMKG_ENTRY,
            "Potensi": "Berpotensi TSUNAMI untuk diteruskan",
            "Dirasakan": "II-III di Sulawesi Tengah",
        }
        drafts = parse_bmkg_quakes({"Infogempa": {"gempa": [entry]}})
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].tsunami_text, entry["Potensi"])
        self.assertEqual(drafts[0].felt_text, entry["Dirasakan"])

    def test_dirasakanだけのエントリは_tsunami_textが_noneになる(self):
        # 📌 2026-12-03 の本番事象の再現 (Node 版テストと同じ原文)
        entry = {
            **BASE_BMKG_ENTRY,
            "Potensi": "",
            "Dirasakan": "Gempa ini dirasakan untuk diteruskan pada masyarakat",
        }
        drafts = parse_bmkg_quakes({"Infogempa": {"gempa": [entry]}})
        self.assertEqual(len(drafts), 1)
        self.assertIsNone(drafts[0].tsunami_text)
        self.assertEqual(drafts[0].felt_text, entry["Dirasakan"])
        self.assertEqual(drafts[0].tsunami_kind, "Unknown")

    def test_potensiだけのエントリは_felt_textが_noneになる(self):
        entry = {k: v for k, v in BASE_BMKG_ENTRY.items() if k != "Dirasakan"}
        drafts = parse_bmkg_quakes({"Infogempa": {"gempa": [entry]}})
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].tsunami_text, BASE_BMKG_ENTRY["Potensi"])
        self.assertIsNone(drafts[0].felt_text)

    def test_インドネシアの下限未満の_m46は落とす(self):
        aceh = {
            **BASE_BMKG_ENTRY,
            "Coordinates": "5.03,94.50",
            "Lintang": "5.03 LU",
            "Bujur": "94.50 BT",
            "Magnitude": "4.6",
            "Wilayah": "Pusat gempa berada di laut 125 km barat Jantho-Aceh Besar",
        }
        self.assertEqual(len(parse_bmkg_quakes({"Infogempa": {"gempa": [aceh]}})), 0)

    def test_parse_bmkg_coordは接尾辞で符号を決める(self):
        self.assertEqual(parse_bmkg_coord("5.03 LU"), 5.03)
        self.assertEqual(parse_bmkg_coord("1.20 LS"), -1.2)
        self.assertEqual(parse_bmkg_coord("94.50 BT"), 94.5)
        self.assertEqual(parse_bmkg_coord("100.10 BB"), -100.1)
        self.assertIsNone(parse_bmkg_coord("abc"))


class CwaIntensityToScaleTest(unittest.TestCase):
    def test_cwa震度階級が気象庁震度コードに対応する(self):
        self.assertEqual(cwa_intensity_to_scale("1級"), 10)
        self.assertEqual(cwa_intensity_to_scale("2級"), 20)
        self.assertEqual(cwa_intensity_to_scale("3級"), 30)
        self.assertEqual(cwa_intensity_to_scale("4級"), 40)
        self.assertEqual(cwa_intensity_to_scale("5弱"), 45)
        self.assertEqual(cwa_intensity_to_scale("5強"), 50)
        self.assertEqual(cwa_intensity_to_scale("6弱"), 55)
        self.assertEqual(cwa_intensity_to_scale("6強"), 60)
        self.assertEqual(cwa_intensity_to_scale("7級"), 70)
        self.assertIsNone(cwa_intensity_to_scale("不明"))
        self.assertIsNone(cwa_intensity_to_scale(None))
        self.assertIsNone(cwa_intensity_to_scale(None))


class ParseCwaQuakesTest(unittest.TestCase):
    def test_有感地震報告_実フィクスチャ(self):
        drafts = parse_cwa_quakes(load_fixture("cwa-felt.json"))
        self.assertGreaterEqual(len(drafts), 9)
        first = drafts[0]
        # 🕐 2026-11-25T16:47:17+08:00 (台湾時間) = 17:47:17 JST
        self.assertEqual(first.time, "2026/11/25 17:47:17")
        self.assertEqual(first.origin_time, "2026/11/25 17:47:17")
        # 🕐 IssueTime 2026-11-25T16:52:14+08:00 = 17:52:14 JST
        self.assertEqual(first.announced_time, "2026/11/25 17:52:14")
        self.assertEqual(first.key, "551:2026/11/25 17:47:17|@21.9,121.5")
        self.assertEqual(first.telegram_id, "cwa:115081")
        self.assertEqual(first.magnitude, 5.5)
        self.assertEqual(first.depth_km, 16.7)
        self.assertTrue(first.foreign)
        # 📳 最大震度は臺東縣蘭嶼の4級 = 40
        self.assertEqual(first.max_scale, 40)
        self.assertEqual(first.top_point, "蘭嶼")
        self.assertFalse(first.top_point_is_area)
        self.assertGreater(len(first.points), 0)
        self.assertTrue(any(p.pref == "臺東縣" and p.scale == 40 for p in first.pref_scales))

    def test_小区域有感地震報告_実フィクスチャ(self):
        drafts = parse_cwa_quakes(load_fixture("cwa-small.json"))
        small = next((d for d in drafts if d.magnitude == 3.1), None)
        self.assertIsNotNone(small)
        # 🕐 2026-11-26T17:24:53+08:00 = 18:24:53 JST
        self.assertEqual(small.time, "2026/11/26 18:24:53")
        # 📳 最大震度2級 = 20 (花蓮縣和平・宜蘭縣南澳)
        self.assertEqual(small.max_scale, 20)
        self.assertTrue(any(p.pref == "花蓮縣" for p in small.pref_scales))

    def test_台湾地域の範囲外は落とし_形式違いは例外にする(self):
        with self.assertRaises(ValueError):
            parse_cwa_quakes(None)
        with self.assertRaises(ValueError):
            parse_cwa_quakes({})
        # 📌 records.Earthquake が空配列なら構造が保証する正当な0件
        self.assertEqual(parse_cwa_quakes({"records": {"Earthquake": []}}), [])
        # 🌍 バヌアツ (台湾地域の範囲外) の報告は取り込まない
        outside = {
            "records": {
                "Earthquake": [
                    {
                        "EarthquakeNo": 1,
                        "IssueTime": "2026-11-25T16:52:14+08:00",
                        "EarthquakeInfo": {
                            "OriginTime": "2026-11-25T16:47:17+08:00",
                            "FocalDepth": 10,
                            "Epicenter": {
                                "Location": "大洋洲 萬那杜群島",
                                "EpicenterLatitude": -13.8,
                                "EpicenterLongitude": 165.7,
                            },
                            "EarthquakeMagnitude": {"MagnitudeValue": 6.9},
                        },
                        "Intensity": {"ShakingArea": []},
                    }
                ]
            }
        }
        self.assertEqual(parse_cwa_quakes(outside), [])

    def test_観測点は座標を運び_地域代表点には座標が付かない(self):
        drafts = parse_cwa_quakes(load_fixture("cwa-felt.json"))
        first = drafts[0]
        station = next((p for p in first.points if p.name == "蘭嶼"), None)
        self.assertIsNotNone(station)
        self.assertEqual(station.lat, 22.037)
        self.assertEqual(station.lon, 121.558)
        for d in drafts:
            for p in d.points:
                if p.is_area:
                    self.assertIsNone(p.lat)
                    self.assertIsNone(p.lon)
                    self.assertNotIn("lat", p.to_dict())
                else:
                    self.assertIsInstance(p.lat, float)
                    self.assertIsInstance(p.lon, float)

    def test_連結した_county_nameは疑似県市にならない(self):
        for name in ("cwa-felt.json", "cwa-small.json"):
            drafts = parse_cwa_quakes(load_fixture(name))
            self.assertGreater(len(drafts), 0)
            for d in drafts:
                for p in [*d.points, *d.pref_scales]:
                    self.assertNotIn("、", p.pref, f"{name}: {p.pref}")
        small = next(d for d in parse_cwa_quakes(load_fixture("cwa-small.json")) if d.magnitude == 3.1)
        self.assertEqual(sorted(p.pref for p in small.pref_scales), ["宜蘭縣", "花蓮縣"])

    def test_単独行の無い県市が混ざるまとめ行は県市ごとの地域代表点に展開される(self):
        data = {
            "records": {
                "Earthquake": [
                    {
                        "EarthquakeNo": 999,
                        "IssueTime": "2026-11-26T17:27:23+08:00",
                        "EarthquakeInfo": {
                            "OriginTime": "2026-11-26T17:24:53+08:00",
                            "FocalDepth": 10,
                            "Epicenter": {
                                "Location": "花蓮縣政府東方海域",
                                "EpicenterLatitude": 24.1,
                                "EpicenterLongitude": 121.9,
                            },
                            "EarthquakeMagnitude": {"MagnitudeValue": 4.0},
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
                                },
                                {"CountyName": "花蓮縣、臺東縣", "AreaIntensity": "3級", "EqStation": []},
                            ]
                        },
                    }
                ]
            }
        }
        drafts = parse_cwa_quakes(data)
        self.assertEqual(len(drafts), 1)
        d = drafts[0]
        taitung = next((p for p in d.points if p.pref == "臺東縣"), None)
        self.assertIsNotNone(taitung)
        self.assertEqual(
            taitung.to_dict(),
            {"pref": "臺東縣", "name": "臺東縣", "scale": 30, "isArea": True},
        )
        self.assertTrue(any(p.pref == "臺東縣" and p.scale == 30 for p in d.pref_scales))
        self.assertTrue(all("、" not in p.pref for p in d.points))

    def test_座標が読めない観測点は座標なしで取り込まれる(self):
        data = {
            "records": {
                "Earthquake": [
                    {
                        "EarthquakeNo": 998,
                        "IssueTime": "2026-11-26T17:27:23+08:00",
                        "EarthquakeInfo": {
                            "OriginTime": "2026-11-26T17:24:53+08:00",
                            "FocalDepth": 10,
                            "Epicenter": {
                                "Location": "花蓮縣政府東方海域",
                                "EpicenterLatitude": 24.1,
                                "EpicenterLongitude": 121.9,
                            },
                            "EarthquakeMagnitude": {"MagnitudeValue": 4.0},
                        },
                        "Intensity": {
                            "ShakingArea": [
                                {
                                    "CountyName": "花蓮縣",
                                    "AreaIntensity": "2級",
                                    "EqStation": [
                                        {
                                            "StationName": "正常",
                                            "SeismicIntensity": "2級",
                                            "StationLatitude": 24.309,
                                            "StationLongitude": 121.749,
                                        },
                                        {
                                            "StationName": "範囲外",
                                            "SeismicIntensity": "1級",
                                            "StationLatitude": 999,
                                            "StationLongitude": 121.0,
                                        },
                                        {"StationName": "欠落", "SeismicIntensity": "1級"},
                                    ],
                                }
                            ]
                        },
                    }
                ]
            }
        }
        drafts = parse_cwa_quakes(data)
        self.assertEqual(len(drafts), 1)
        stations = {p.name: p for p in drafts[0].points if not p.is_area}
        self.assertEqual(stations["正常"].lat, 24.309)
        self.assertEqual(stations["正常"].lon, 121.749)
        self.assertIsNone(stations["範囲外"].lat)
        self.assertIsNone(stations["範囲外"].lon)
        self.assertIsNone(stations["欠落"].lat)


if __name__ == "__main__":
    unittest.main()
