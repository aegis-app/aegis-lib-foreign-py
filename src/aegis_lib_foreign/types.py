"""地震情報のイベント型 (Node 版 aegis-lib-foreign の types の Python 版)。

📌 封筒 (A2sEventBase) を含むフィールド名・規則は Node 版と同一に
保ち、`to_dict()` は Node 版のオブジェクトと同じ camelCase の
辞書を返す (言語間契約。tests/test_contract.py で Node 版の出力
と一致することを固定している)。
📌 地震は foreign / p2p / dmdss の3経路が同じイベント形を出す
ため、本パッケージが型の正を持つ (SPLIT-PLAN §2)。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# 🌊 津波の見通し (tsunamiKind) の閉じた語彙 (判断記録 24)。
# 国外経路 (USGS / EMSC / BMKG / CWA) が出すのは
# {None, Warning, Unknown} の部分集合
TSUNAMI_KINDS: tuple[str, ...] = (
    "None",
    "Checking",
    "NonEffective",
    "Forecast",
    "Advisory",
    "Warning",
    "Unknown",
)


def normalize_tsunami_kind(value: object) -> str:
    """tsunamiKind の正規化。語彙外 (未知の分類・空・非文字列) は "Unknown" へ倒す。"""
    return value if isinstance(value, str) and value in TSUNAMI_KINDS else "Unknown"


@dataclass
class QuakePrefScale:
    """都道府県 (県市) 別の最大震度。"""

    pref: str
    scale: float

    def to_dict(self) -> dict:
        return {"pref": self.pref, "scale": self.scale}


@dataclass
class QuakePoint:
    """震度観測点・地域代表点。

    📍 lat / lon は観測点 (is_area=False) の座標。CWA の観測点
    だけが上流 (EqStation) から座標を持つ。座標が無い点は
    Node 版のオブジェクトと同様、to_dict() に lat / lon の
    キー自体を含めない (判断記録 14)。
    """

    pref: str
    name: str
    scale: float
    is_area: bool
    lat: float | None = None
    lon: float | None = None

    def to_dict(self) -> dict:
        d: dict = {
            "pref": self.pref,
            "name": self.name,
            "scale": self.scale,
            "isArea": self.is_area,
        }
        if self.lat is not None:
            d["lat"] = self.lat
        if self.lon is not None:
            d["lon"] = self.lon
        return d


@dataclass
class QuakeLgArea:
    """都道府県・区域ごとの最大長周期地震動階級。"""

    pref: str
    name: str
    max_lg_int: float

    def to_dict(self) -> dict:
        return {"pref": self.pref, "name": self.name, "maxLgInt": self.max_lg_int}


@dataclass
class QuakeLgStation:
    """観測点ごとの長周期地震動階級。"""

    name: str
    lg_int: float

    def to_dict(self) -> dict:
        return {"name": self.name, "lgInt": self.lg_int}


@dataclass
class QuakeLgInfo:
    """長周期地震動の観測情報 (VXSE62 由来。DMDSS 経路だけが持つ)。"""

    max_lg_int: float
    category: float | None
    areas: list[QuakeLgArea] = field(default_factory=list)
    stations: list[QuakeLgStation] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "maxLgInt": self.max_lg_int,
            "category": self.category,
            "areas": [a.to_dict() for a in self.areas],
            "stations": [s.to_dict() for s in self.stations],
        }


@dataclass
class QuakeDraft:
    """地震イベントの下書き (封筒の id / source / sources /
    received_at / updated_at を除いたもの。Node 版 QuakeDraft 相当)。

    📌 長周期地震動 (lg) は DMDSS 経路だけが持つため下書きの
    形には含めない (国外経路の下書きには現れない)。
    """

    kind: Literal["quake"]
    # 🌍 同一視キー ("551:<発生時刻>|@<緯度1桁>,<経度1桁>")
    key: str
    # 📌 最初に取り込んだ電文・報告の ID (経路ごとの語彙)
    telegram_id: str
    # 🕐 代表時刻 (P2P 表記 "2026/11/19 06:41:00")
    time: str
    # 🕐 主電文の発表時刻 (P2P 表記)
    announced_time: str
    # 🕐 発生時刻 (P2P 表記)。キーに埋め込まれる時刻と一致する
    origin_time: str
    # 🌍 震源地名 (各機関の原文)
    hypocenter: str
    magnitude: float | None
    # 📌 深さ (km)。None は不明、0 は「ごく浅い」
    depth_km: float | None
    # 📳 最大震度コード (10=1, 45=5弱, 70=7)。-1 は不明 (国外地震)
    max_scale: float
    # 🌊 津波の見通し (TSUNAMI_KINDS の閉じた語彙)
    tsunami_kind: str
    # 🌊 津波に関する原文コメント。無ければ None
    tsunami_text: str | None
    # 🌍 国外地震情報かどうか
    foreign: bool
    # 🚨 issue の種別 (Foreign 等) と訂正区分
    issue_type: str
    issue_correct: str
    lat: float | None
    lon: float | None
    # 📳 最大震度を観測した地点名 (あれば)。地域震度の場合は top_point_is_area=True
    top_point: str | None
    top_point_is_area: bool
    # 📳 都道府県別の最大震度 (降順)
    pref_scales: list[QuakePrefScale] = field(default_factory=list)
    # 📳 観測点・地域の全点
    points: list[QuakePoint] = field(default_factory=list)
    # 📳 有感報告の原文 (BMKG の Dirasakan)。津波の見通しではない
    # ため tsunami_text とは分けて持つ (DESIGN 判断記録 1)。BMKG
    # 経路だけが持ち、他経路では None。BMKG の "-" (報告なしの
    # プレースホルダ) も None へ倒す
    felt_text: str | None = None

    def to_dict(self) -> dict:
        """Node 版のオブジェクトと同一形状 (camelCase) の辞書。"""
        return {
            "kind": self.kind,
            "key": self.key,
            "telegramId": self.telegram_id,
            "time": self.time,
            "announcedTime": self.announced_time,
            "originTime": self.origin_time,
            "hypocenter": self.hypocenter,
            "magnitude": self.magnitude,
            "depthKm": self.depth_km,
            "maxScale": self.max_scale,
            "tsunamiKind": self.tsunami_kind,
            "tsunamiText": self.tsunami_text,
            "feltText": self.felt_text,
            "foreign": self.foreign,
            "issueType": self.issue_type,
            "issueCorrect": self.issue_correct,
            "lat": self.lat,
            "lon": self.lon,
            "topPoint": self.top_point,
            "topPointIsArea": self.top_point_is_area,
            "prefScales": [p.to_dict() for p in self.pref_scales],
            "points": [p.to_dict() for p in self.points],
        }


@dataclass
class QuakeEvent(QuakeDraft):
    """地震情報イベント (封筒つき。Node 版 QuakeEvent 相当)。

    封筒フィールド (id / source / sources / received_at /
    updated_at) はハブのストアが割り当てるため、下書き
    (QuakeDraft) には含まれない。lg は DMDSS 経路だけが持つ
    任意フィールドで、無い場合は to_dict() に含めない。
    """

    id: str = ""
    source: str = ""
    sources: tuple[str, ...] = ()
    received_at: str = ""
    updated_at: str = ""
    lg: QuakeLgInfo | None = None

    def to_dict(self) -> dict:
        base = super().to_dict()
        d: dict = {
            "kind": base["kind"],
            "id": self.id,
            "key": base["key"],
            "source": self.source,
            "sources": list(self.sources),
            **{k: v for k, v in base.items() if k not in ("kind", "key")},
            "receivedAt": self.received_at,
            "updatedAt": self.updated_at,
        }
        if self.lg is not None:
            d["lg"] = self.lg.to_dict()
        return d
