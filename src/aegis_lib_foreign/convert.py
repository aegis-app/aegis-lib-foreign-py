"""国外地震の変換 (USGS / EMSC / BMKG / CWA) (Python 版)。

Node 版 aegis-lib-foreign の convert の移植。日本に影響しうる
地域 (千島列島・カムチャツカ・サハリン沖、台湾、フィリピン、
インドネシア) の地震を、各機関の公開データから共通フォーマット
の地震イベント (kind="quake", foreign=True) へ変換する
(判断記録 7・9)。

📌 Node 版との表現差 (意図的に残すもの。README にも明記):
- 時刻文字列の解釈は ISO 8601 を基本とする。JavaScript の
  Date が解釈する BMKG の "28 Nov 2026 15:30:40" 形 (Tanggal +
  Jam のフォールバック) は、JS が実行環境のローカル時刻として
  解釈するのに対し、本移植では UTC として解釈する。また
  オフセットの無い ISO 表記も UTC として解釈する (JS は
  ローカル時刻として解釈する)
- それ以外の出力に影響する JS の癖 (座標キーの toFixed 丸め
  など) は aegis-lib-core 側で再現済みのものを使う
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from aegis_lib_core import depth_or_null, num_or_null, rounded_coord_key

from .types import QuakeDraft, QuakePoint, QuakePrefScale, normalize_tsunami_kind

_JST = timezone(timedelta(hours=9))
_MISSING = object()


def format_p2p_time(d: datetime) -> str:
    """Date を P2P 表記 (JST、"2026/11/19 06:41:00") へ整形する。

    地震系の全経路が同一視キーと時刻表記で共有する家族共通の
    規則 (Node 版 formatP2pTime と同一)。
    """
    return d.astimezone(_JST).strftime("%Y/%m/%d %H:%M:%S")


def _to_iso_z(d: datetime) -> str:
    """JavaScript の Date#toISOString() と同じ文字列 ("...T...ss.sssZ")。"""
    u = d.astimezone(timezone.utc)
    return u.strftime("%Y-%m-%dT%H:%M:%S.") + f"{u.microsecond // 1000:03d}Z"


def _js_str(v: object) -> str:
    """JavaScript の String() 変換 (数値・真偽値の表記を揃える)。"""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _parse_js_date_string(s: str) -> datetime | None:
    """JavaScript の new Date(文字列) に相当する解釈 (ISO 8601 基本)。"""
    t = s.strip()
    if t == "":
        return None
    try:
        d = datetime.fromisoformat(t)
    except ValueError:
        d = None
    if d is None:
        # BMKG の Tanggal + Jam ("28 Nov 2026 15:30:40") 形。
        # JS はローカル時刻として解釈するが、本移植では UTC と
        # して解釈する (モジュール冒頭の表現差を参照)
        try:
            d = datetime.strptime(t, "%d %b %Y %H:%M:%S")
        except ValueError:
            return None
        return d.replace(tzinfo=timezone.utc)
    if d.tzinfo is None:
        # オフセットの無い ISO 表記は UTC として解釈する (同上)
        d = d.replace(tzinfo=timezone.utc)
    return d


def _date_or_null(v: object) -> datetime | None:
    """時刻らしい値を datetime に変換する (epoch ミリ秒・ISO 8601 文字列)。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        if not math.isfinite(v):
            return None
        try:
            return datetime.fromtimestamp(v / 1000, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(v, str) and v.strip() != "":
        return _parse_js_date_string(v)
    return None


def _coord_or_null(
    lat: float | None, lon: float | None
) -> tuple[float | None, float | None]:
    """座標の妥当性確認 (範囲外は震源未確定として None に倒す)。"""
    lat_ok = lat is not None and -90 <= lat <= 90
    lon_ok = lon is not None and -180 <= lon <= 180
    return (lat, lon) if lat_ok and lon_ok else (None, None)


def _at(seq: object, i: int) -> object:
    """配列の i 番目 (配列でない・範囲外は None。JS の undefined 相当)。"""
    if isinstance(seq, list) and 0 <= i < len(seq):
        return seq[i]
    return None


def _as_dict(v: object) -> dict:
    return v if isinstance(v, dict) else {}


# ------------------------------------------
# 🗺️ 対象地域 (範囲と保存の下限マグニチュード)
# ------------------------------------------
@dataclass(frozen=True)
class ForeignRegion:
    # 🗺️ 地域名 (コード・ログ・文書で使う識別子)
    name: str  # "kuril" | "taiwan" | "philippines" | "indonesia"
    # 📍 緯度の範囲 (南端・北端)
    lat_min: float
    lat_max: float
    # 📍 経度の範囲 (西端・東端)
    lon_min: float
    lon_max: float
    # 📳 保存する最小マグニチュード
    min_magnitude: float

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "latMin": self.lat_min,
            "latMax": self.lat_max,
            "lonMin": self.lon_min,
            "lonMax": self.lon_max,
            "minMagnitude": self.min_magnitude,
        }


# 🗺️ 対象地域の一覧。重なる範囲 (フィリピン南部とインドネシア
# 北部) は先に一致した地域を採用するため、より日本に近い地域
# から並べる
FOREIGN_REGIONS: tuple[ForeignRegion, ...] = (
    ForeignRegion("kuril", 41, 61, 142, 163, 5.0),
    ForeignRegion("taiwan", 20, 26.5, 118, 123.5, 4.5),
    ForeignRegion("philippines", 4, 19.5, 116, 127.5, 5.0),
    ForeignRegion("indonesia", -11, 6, 94, 141, 5.5),
)


def foreign_region_for(lat: float | None, lon: float | None) -> ForeignRegion | None:
    """座標が属する対象地域を返す (範囲外は None)。"""
    if lat is None or lon is None:
        return None
    for r in FOREIGN_REGIONS:
        if r.lat_min <= lat <= r.lat_max and r.lon_min <= lon <= r.lon_max:
            return r
    return None


# ------------------------------------------
# 🌍 共通の下書き生成
# ------------------------------------------
@dataclass
class _ForeignQuakeInput:
    telegram_id: str
    origin: datetime
    announced: datetime
    hypocenter: str
    magnitude: float | None
    depth_km: float | None
    lat: float | None
    lon: float | None
    tsunami_kind: str
    tsunami_text: str | None
    # 📳 有感報告の原文 (BMKG の Dirasakan)。津波とは別物なので
    # tsunami_text へは混ぜない (DESIGN 判断記録 1)
    felt_text: str | None


def _build_foreign_draft(inp: _ForeignQuakeInput, bmkg_loose: bool = False) -> QuakeDraft | None:
    """対象地域と下限マグニチュードでふるいにかけ、残れば下書きを作る。

    BMKG はインドネシア専業の機関であり自国の地震については
    権威的なため、範囲外でも M5 以上ならインドネシア地域として
    扱う (bmkg_loose が True の場合。判断記録 7)。
    """
    region = foreign_region_for(inp.lat, inp.lon)
    if region is None and bmkg_loose and inp.magnitude is not None and inp.magnitude >= 5:
        region = next((r for r in FOREIGN_REGIONS if r.name == "indonesia"), None)
    if region is None:
        return None
    if inp.magnitude is None or inp.magnitude < region.min_magnitude:
        return None
    time = format_p2p_time(inp.origin)
    coord_key = rounded_coord_key(inp.lat, inp.lon)
    return QuakeDraft(
        kind="quake",
        key=f"551:{time}|{coord_key if coord_key else inp.hypocenter}",
        telegram_id=inp.telegram_id,
        time=time,
        announced_time=format_p2p_time(inp.announced),
        origin_time=time,
        hypocenter=inp.hypocenter if inp.hypocenter else "不明",
        magnitude=inp.magnitude,
        depth_km=inp.depth_km,
        # 📳 国外地震は震度観測が無いため不明センチネル -1 (P2P Foreign と同じ)
        max_scale=-1,
        # 🌊 全経路の合流点で閉じた語彙へ正規化する (判断記録 24)
        tsunami_kind=normalize_tsunami_kind(inp.tsunami_kind),
        tsunami_text=inp.tsunami_text,
        felt_text=inp.felt_text,
        foreign=True,
        issue_type="Foreign",
        issue_correct="",
        lat=inp.lat,
        lon=inp.lon,
        top_point=None,
        top_point_is_area=False,
        pref_scales=[],
        points=[],
    )


def _sort_desc(drafts: list[QuakeDraft]) -> list[QuakeDraft]:
    """発生時刻 (P2P 表記) の降順。JS の安定ソートと同じく、同点は入力順を保つ。"""
    return sorted(drafts, key=lambda d: d.time, reverse=True)


# ------------------------------------------
# 🇺🇸 USGS (GeoJSON フィード)
# ------------------------------------------
def parse_usgs_quakes(data: object) -> list[QuakeDraft]:
    """USGS GeoJSON フィードを下書きへ変換する。

    features が配列でない応答は形式変更として例外にする
    (判断記録 37。「正常・0件」に化けさせない)。
    """
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list):
        raise ValueError("USGS の応答に features 配列がありません (形式変更の疑い)")
    out: list[QuakeDraft] = []
    for f in features:
        props = _as_dict(f.get("properties")) if isinstance(f, dict) else {}
        type_v = props.get("type", _MISSING)
        if type_v is not _MISSING and type_v != "earthquake":
            continue
        geometry = f.get("geometry") if isinstance(f, dict) else None
        coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
        if not isinstance(coords, list):
            coords = []
        lat, lon = _coord_or_null(num_or_null(_at(coords, 1)), num_or_null(_at(coords, 0)))
        origin = _date_or_null(props.get("time"))
        if origin is None:
            continue
        mag_raw = num_or_null(props.get("mag"))
        # 🌊 USGS の tsunami フラグ: 1 なら Warning、0 なら None、不明は Unknown
        tsunami_flag = num_or_null(props.get("tsunami"))
        fid = f.get("id") if isinstance(f, dict) else None
        draft = _build_foreign_draft(
            _ForeignQuakeInput(
                telegram_id=_js_str(fid) if fid is not None else "",
                origin=origin,
                announced=_date_or_null(props.get("updated")) or origin,
                hypocenter=_js_str(props["place"]).strip() if props.get("place") is not None else "",
                magnitude=mag_raw if mag_raw is not None and mag_raw >= 0 else None,
                depth_km=depth_or_null(_at(coords, 2)),
                lat=lat,
                lon=lon,
                tsunami_kind="Warning" if tsunami_flag == 1 else "None" if tsunami_flag == 0 else "Unknown",
                tsunami_text=None,
                felt_text=None,
            )
        )
        if draft is not None:
            out.append(draft)
    return _sort_desc(out)


# ------------------------------------------
# 🇪🇺 EMSC / SeismicPortal (FDSN JSON)
# ------------------------------------------
def parse_emsc_quakes(data: object) -> list[QuakeDraft]:
    """EMSC (SeismicPortal) の FDSN JSON を下書きへ変換する。

    features が配列でない応答は形式変更として例外にする
    (判断記録 37)。
    """
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list):
        raise ValueError("EMSC の応答に features 配列がありません (形式変更の疑い)")
    out: list[QuakeDraft] = []
    for f in features:
        props = _as_dict(f.get("properties")) if isinstance(f, dict) else {}
        geometry = f.get("geometry") if isinstance(f, dict) else None
        coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
        if not isinstance(coords, list):
            coords = []
        lat_v = num_or_null(props.get("lat"))
        if lat_v is None:
            lat_v = num_or_null(_at(coords, 1))
        lon_v = num_or_null(props.get("lon"))
        if lon_v is None:
            lon_v = num_or_null(_at(coords, 0))
        lat, lon = _coord_or_null(lat_v, lon_v)
        time_v = props.get("time")
        if time_v is None:
            time_v = props.get("datetime")
        origin = _date_or_null(time_v)
        if origin is None:
            continue
        mag_raw = num_or_null(props.get("mag"))
        unid = props.get("unid")
        if unid is None:
            unid = props.get("source_id")
        if unid is None and isinstance(f, dict):
            unid = f.get("id")
        announced_v = props.get("lastupdate")
        if announced_v is None:
            announced_v = props.get("updated")
        depth_v = depth_or_null(props.get("depth"))
        if depth_v is None:
            depth_v = depth_or_null(_at(coords, 2))
        region_v = props.get("flynn_region")
        draft = _build_foreign_draft(
            _ForeignQuakeInput(
                telegram_id=_js_str(unid) if unid is not None else "",
                origin=origin,
                announced=_date_or_null(announced_v) or origin,
                hypocenter=_js_str(region_v).strip() if region_v is not None else "",
                magnitude=mag_raw if mag_raw is not None and mag_raw >= 0 else None,
                depth_km=depth_v,
                lat=lat,
                lon=lon,
                # 🌊 EMSC のカタログには津波の見通しが無いため Unknown とする
                tsunami_kind="Unknown",
                tsunami_text=None,
                felt_text=None,
            )
        )
        if draft is not None:
            out.append(draft)
    return _sort_desc(out)


# ------------------------------------------
# 🇮🇩 BMKG (インドネシア気象気候地球物理庁)
# ------------------------------------------
_BMKG_COORD_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(LU|LS|BT|BB)?", re.IGNORECASE)


def parse_bmkg_coord(raw: object) -> float | None:
    """BMKG の接尾辞つき座標文字列を符号つき数値へ変換する。

    LU = 北緯 (+) / LS = 南緯 (-) / BT = 東経 (+) / BB = 西経 (-)。
    """
    if not isinstance(raw, str):
        return num_or_null(raw)
    m = _BMKG_COORD_RE.search(raw.strip())
    if m is None:
        return None
    n = float(m.group(1))
    if not math.isfinite(n):
        return None
    suffix = (m.group(2) or "").upper()
    if suffix in ("LS", "BB"):
        n = -abs(n)
    return n


def _bmkg_tsunami_kind(potensi: str) -> str:
    """BMKG の Potensi (津波の可能性の原文) を P2P の語彙へ寄せる。

    ⚠️ 否定文 ("Tidak berpotensi tsunami") が肯定の部分文字列を
    含むため、否定を先に判定する。
    """
    if re.search(r"tidak\s+berpotensi", potensi, re.IGNORECASE):
        return "None"
    if re.search(r"berpotensi\s+tsunami", potensi, re.IGNORECASE):
        return "Warning"
    return "Unknown"


def _parse_bmkg_entry(entry: object) -> QuakeDraft | None:
    if not isinstance(entry, dict):
        return None
    # 🕐 DateTime は UTC の ISO 8601。無い場合は Tanggal + Jam
    # (WIB = UTC+7) から組み立てる
    origin = _date_or_null(entry.get("DateTime"))
    if origin is None and isinstance(entry.get("Tanggal"), str) and isinstance(entry.get("Jam"), str):
        jam = re.sub(r"\s*WIB\s*", "", entry["Jam"], count=1, flags=re.IGNORECASE)
        origin = _date_or_null(f"{entry['Tanggal']} {jam}")
    if origin is None:
        return None
    # 📍 Coordinates ("lat,lon") を優先し、無ければ Lintang / Bujur
    lat: float | None = None
    lon: float | None = None
    coords_raw = entry.get("Coordinates")
    if isinstance(coords_raw, str) and "," in coords_raw:
        parts = coords_raw.split(",")
        lat = num_or_null(parts[0])
        lon = num_or_null(parts[1]) if len(parts) > 1 else None
    if lat is None or lon is None:
        lat = parse_bmkg_coord(entry.get("Lintang"))
        lon = parse_bmkg_coord(entry.get("Bujur"))
    lat, lon = _coord_or_null(lat, lon)
    mag_raw = num_or_null(entry.get("Magnitude"))
    potensi = entry["Potensi"] if isinstance(entry.get("Potensi"), str) else ""
    # 📳 有感情報 (Dirasakan) は揺れの体感報告であり津波の見通しでは
    # ないため、専用の felt_text へ分ける (DESIGN 判断記録 1)。以前は
    # Potensi が無い場合に tsunami_text へ流用しており、表示側で
    # 「津波 (Tsunami)」の見出しに有感文が載る不具合があった
    # (2026-12-03 の本番事象)。"-" は BMKG の「報告なし」
    # プレースホルダのため None へ倒す
    dirasakan = entry.get("Dirasakan")
    felt_raw = dirasakan.strip() if isinstance(dirasakan, str) else ""
    felt = dirasakan if felt_raw != "" and felt_raw != "-" else None
    kedalaman = entry.get("Kedalaman")
    if isinstance(kedalaman, str):
        kedalaman = re.sub(r"km", "", kedalaman, count=1, flags=re.IGNORECASE)
    dt_raw = entry.get("DateTime")
    wilayah = entry.get("Wilayah")
    return _build_foreign_draft(
        _ForeignQuakeInput(
            telegram_id=f"bmkg:{_js_str(dt_raw) if dt_raw is not None else _to_iso_z(origin)}",
            origin=origin,
            announced=origin,
            hypocenter=_js_str(wilayah).strip() if wilayah is not None else "",
            magnitude=mag_raw if mag_raw is not None and mag_raw >= 0 else None,
            # 📌 Kedalaman は "10 km" のような文字列
            depth_km=depth_or_null(kedalaman),
            lat=lat,
            lon=lon,
            tsunami_kind=_bmkg_tsunami_kind(potensi),
            # 🌊 tsunami_text は Potensi (津波の可能性の原文) だけを入れる
            tsunami_text=potensi if potensi.strip() != "" else None,
            felt_text=felt,
        ),
        bmkg_loose=True,
    )


def parse_bmkg_quakes(data: object) -> list[QuakeDraft]:
    """BMKG のフィード (gempaterkini / autogempa のどちらでも) を変換する。

    Infogempa.gempa が無い・想定外の型の応答は形式変更として
    例外にする (判断記録 37)。
    """
    gempa: object = None
    if isinstance(data, dict):
        infogempa = data.get("Infogempa")
        if isinstance(infogempa, dict):
            gempa = infogempa.get("gempa")
    if gempa is None or not isinstance(gempa, (list, dict)):
        raise ValueError("BMKG の応答に Infogempa.gempa がありません (形式変更の疑い)")
    entries = gempa if isinstance(gempa, list) else [gempa]
    out: list[QuakeDraft] = []
    for entry in entries:
        draft = _parse_bmkg_entry(entry)
        if draft is not None:
            out.append(draft)
    return _sort_desc(out)


# ------------------------------------------
# 🇹🇼 台湾中央気象署 CWA (Open Data API)
# ------------------------------------------
# 📳 CWA 震度階級 → 気象庁震度コード (10=1 … 45=5弱, 50=5強,
# 55=6弱, 60=6強, 70=7)。実表記は "4級" のように「級」がつく
# (5弱・5強・6弱・6強にはつかない) ため、末尾の「級」を外して
# から引く
_CWA_INTENSITY_SCALE: dict[str, int] = {
    "1": 10,
    "2": 20,
    "3": 30,
    "4": 40,
    "5弱": 45,
    "5強": 50,
    "6弱": 55,
    "6強": 60,
    "7": 70,
}


def cwa_intensity_to_scale(raw: object) -> int | None:
    """CWA の震度表記を気象庁震度コードへ変換する (不明は None)。"""
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        return None
    s = _js_str(raw).strip()
    if s.endswith("級"):
        s = s[:-1]
    return _CWA_INTENSITY_SCALE.get(s)


def _parse_cwa_entry(entry: object) -> QuakeDraft | None:
    if not isinstance(entry, dict):
        return None
    info = _as_dict(entry.get("EarthquakeInfo"))
    # 🕐 OriginTime / IssueTime は UTC+8 の ISO 8601 (オフセットつき)
    origin = _date_or_null(info.get("OriginTime"))
    if origin is None:
        return None
    announced = _date_or_null(entry.get("IssueTime")) or origin
    epi = _as_dict(info.get("Epicenter"))
    lat, lon = _coord_or_null(
        num_or_null(epi.get("EpicenterLatitude")),
        num_or_null(epi.get("EpicenterLongitude")),
    )
    if lat is None or lon is None:
        return None
    # 🗺️ 台湾地域の範囲内だけを対象にする
    region = foreign_region_for(lat, lon)
    if region is None or region.name != "taiwan":
        return None
    mag_obj = _as_dict(info.get("EarthquakeMagnitude"))
    mag_raw = num_or_null(mag_obj.get("MagnitudeValue"))
    magnitude = mag_raw if mag_raw is not None and mag_raw >= 0 else None
    if magnitude is None:
        return None
    # 📌 保存の下限マグニチュードは設けない: CWA 自身が「有感
    # (震度観測あり)」と判定した報告だけが載る既製のリストの
    # ため (判断記録 9)

    # 📳 震度観測: 県市 (地域代表) と観測点の両方を points に積む。
    # 観測点は EqStation の座標も運ぶ (地図表示用)。地域代表点は
    # 単一の座標を持たないため付けない (判断記録 14)
    points: list[QuakePoint] = []
    intensity = _as_dict(entry.get("Intensity"))
    shaking = intensity.get("ShakingArea")
    if isinstance(shaking, list):
        # 🏝️ E-A0016-001 は同報内に複数県市を「、」で連結した
        # まとめ行 (観測点なし) を混ぜてくる。名前が挙がった県市
        # がすべて同報内に単独行としても現れる場合、まとめ行は
        # 丸ごと落とす。単独行が無い県市が混ざる場合だけ、まとめ
        # 行の震度で県市ごとの地域代表点に展開する。どちらの
        # 場合も連結名が pref に残ることはない (判断記録 14)
        own_counties: set[str] = set()
        for area in shaking:
            name = _js_str(_as_dict(area).get("CountyName")).strip() if _as_dict(area).get("CountyName") is not None else ""
            if name != "" and "、" not in name:
                own_counties.add(name)
        for area in shaking:
            area_d = _as_dict(area)
            county_raw = area_d.get("CountyName")
            county = _js_str(county_raw).strip() if county_raw is not None else ""
            if not county:
                continue
            area_scale = cwa_intensity_to_scale(area_d.get("AreaIntensity"))
            if "、" in county:
                names = [s.strip() for s in county.split("、")]
                names = [s for s in names if s != ""]
                if len(names) == 0 or all(n in own_counties for n in names):
                    continue
                if area_scale is not None:
                    for name in names:
                        points.append(QuakePoint(pref=name, name=name, scale=area_scale, is_area=True))
                # 📌 まとめ行の観測点は県市への帰属が決められないため積まない
                continue
            if area_scale is not None:
                points.append(QuakePoint(pref=county, name=county, scale=area_scale, is_area=True))
            stations = area_d.get("EqStation")
            if not isinstance(stations, list):
                continue
            for st in stations:
                st_d = _as_dict(st)
                scale = cwa_intensity_to_scale(st_d.get("SeismicIntensity"))
                name_raw = st_d.get("StationName")
                name = _js_str(name_raw).strip() if name_raw is not None else ""
                if scale is not None and name != "":
                    st_lat, st_lon = _coord_or_null(
                        num_or_null(st_d.get("StationLatitude")),
                        num_or_null(st_d.get("StationLongitude")),
                    )
                    if st_lat is not None and st_lon is not None:
                        points.append(
                            QuakePoint(pref=county, name=name, scale=scale, is_area=False, lat=st_lat, lon=st_lon)
                        )
                    else:
                        points.append(QuakePoint(pref=county, name=name, scale=scale, is_area=False))
    max_scale: float = max((p.scale for p in points), default=-1)
    # 📳 都道府県 (県市) 別の最大震度と最大震度地点 (地域代表より観測点を優先)
    pref_max: dict[str, float] = {}
    for pt in points:
        pref_max[pt.pref] = max(pref_max.get(pt.pref, 0), pt.scale)
    pref_scales = [
        QuakePrefScale(pref=pref, scale=scale)
        for pref, scale in sorted(pref_max.items(), key=lambda kv: kv[1], reverse=True)
    ]
    at_max = [p for p in points if p.scale == max_scale]
    top = next((p for p in at_max if not p.is_area), at_max[0] if at_max else None)

    time = format_p2p_time(origin)
    coord_key = rounded_coord_key(lat, lon)
    no = entry.get("EarthquakeNo", _MISSING)
    if no is not _MISSING and no is not None and _js_str(no).strip() != "":
        telegram_id = f"cwa:{_js_str(no)}"
    else:
        telegram_id = f"cwa:{_to_iso_z(origin)}"
    location = epi.get("Location")
    hypocenter = _js_str(location).strip() if location is not None else ""
    # 📌 キーのフォールバックは Node 版どおり Location の原文 (未整形) を使う
    key_fallback = _js_str(location) if location is not None else ""
    return QuakeDraft(
        kind="quake",
        key=f"551:{time}|{coord_key if coord_key else key_fallback}",
        telegram_id=telegram_id,
        time=time,
        announced_time=format_p2p_time(announced),
        origin_time=time,
        hypocenter=hypocenter if hypocenter else "不明",
        magnitude=magnitude,
        depth_km=depth_or_null(info.get("FocalDepth")),
        max_scale=max_scale,
        # 🌊 地震報告データセットに津波の見通しは含まれないため Unknown
        tsunami_kind="Unknown",
        tsunami_text=None,
        foreign=True,
        issue_type="Foreign",
        issue_correct="",
        lat=lat,
        lon=lon,
        top_point=(top.name or top.pref) if top is not None else None,
        top_point_is_area=top.is_area if top is not None else False,
        pref_scales=pref_scales,
        points=points,
    )


def parse_cwa_quakes(data: object) -> list[QuakeDraft]:
    """CWA のフィード (E-A0015-001 / E-A0016-001 のどちらでも) を変換する。

    包みは records.Earthquake[] が実形式だが、datastore の汎用
    形式 (result.records) でも読めるよう両対応にする。地震リスト
    が配列でない応答 (エラー応答など) は形式変更として例外に
    する。records.Earthquake が空配列の場合は構造が保証する
    正当な0件として扱う (判断記録 37)。
    """
    records: object = None
    if isinstance(data, dict):
        records = data.get("records")
        if records is None:
            result = data.get("result")
            if isinstance(result, dict):
                records = result.get("records")
    if isinstance(records, list):
        lst: object = records
    elif isinstance(records, dict):
        lst = records.get("Earthquake")
    else:
        lst = None
    if not isinstance(lst, list):
        raise ValueError("CWA の応答に地震リストがありません (形式変更の疑い)")
    out: list[QuakeDraft] = []
    for entry in lst:
        draft = _parse_cwa_entry(entry)
        if draft is not None:
            out.append(draft)
    return _sort_desc(out)
