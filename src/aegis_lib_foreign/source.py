"""国外地震の取り込み (USGS / EMSC / BMKG / CWA) (Python 版)。

Node 版 aegis-lib-foreign の source の移植。各機関の公開フィード
を取得し、変換器 (convert) で共通フォーマットの下書きへ変換
する。本モジュールは取得だけを担い、地域フィルタと変換規則は
変換器側に一本化する。

📌 Node 版との表現差: Node 版は BMKG / CWA の複数フィードを
並行取得するが、本移植は同期 API のため逐次取得する。返る
下書きの集合と並び (フィード順) は同一。
"""

from __future__ import annotations

import json
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Callable

from aegis_lib_core import USER_AGENT

from .convert import parse_bmkg_quakes, parse_cwa_quakes, parse_emsc_quakes, parse_usgs_quakes
from .types import QuakeDraft

# 🌐 USGS GeoJSON サマリフィード (M4.5+、過去1日分。1分更新、キー不要)
USGS_FEED_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"

# 🌐 EMSC (SeismicPortal) FDSN イベントサービスのベース URL
EMSC_FDSN_URL = "https://www.seismicportal.eu/fdsnws/event/1/query"

# 🌐 BMKG (インドネシア) の地震フィード。キー不要、出典明示が条件
BMKG_LATEST_URL = "https://data.bmkg.go.id/DataMKG/TEWS/autogempa.json"
BMKG_RECENT_URL = "https://data.bmkg.go.id/DataMKG/TEWS/gempaterkini.json"

# 🌐 CWA の datastore API ベース URL。授權碼 (API キー) が必要
CWA_DATASTORE_URL = "https://opendata.cwa.gov.tw/api/v1/rest/datastore"
# 📦 有感地震報告と小区域有感地震報告。形式は共通で変換器も共用する
CWA_DATASET_FELT = "E-A0015-001"
CWA_DATASET_SMALL = "E-A0016-001"

# 取得1回分の関数 (URL・ヘッダー・タイムアウト秒 → 解釈済み JSON)。
# テストではこの単位で差し替える
RequestJson = Callable[[str, dict, float], object]


class HttpError(Exception):
    """HTTP ステータス由来の失敗。4xx か 5xx かでリトライ可否を判定するために使う。"""

    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} ({url})")
        self.status = status
        self.url = url


def _request_json(url: str, headers: dict, timeout_s: float) -> object:
    """1回の HTTP 取得 (User-Agent 等のヘッダーつき)。

    成功時は解釈済み JSON。HTTP エラーは HttpError、通信エラーと
    JSON 解釈失敗はそのまま送出する (Node 版 fetch の作法と同じく、
    リトライ側で「HttpError の 4xx 以外はリトライ可否を判定する」)。
    """
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as res:
            body: bytes = res.read()
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, url) from e
    return json.loads(body.decode("utf-8"))


def fetch_json_with_retry(
    url: str,
    *,
    delays_ms: tuple[int, ...] = (1000, 3000),
    timeout_ms: int = 15000,
    _request: RequestJson | None = None,
) -> object:
    """リトライつきで JSON を取得する。

    規則は Node 版と同一: ネットワークエラーと HTTP 5xx のみ
    最大3回 (初回+リトライ2回、待機 1秒→3秒)、4xx は即失敗。
    """
    request = _request if _request is not None else _request_json
    headers = {"User-Agent": USER_AGENT}
    last_error: Exception | None = None
    for attempt in range(len(delays_ms) + 1):
        try:
            return request(url, headers, timeout_ms / 1000)
        except HttpError as err:
            # ⏳ 4xx は即失敗。それ以外 (ネットワークエラー・5xx) はリトライする
            if err.status < 500:
                raise
            last_error = err
        except Exception as err:  # noqa: BLE001 (Node 版も Error 種別を問わずリトライする)
            last_error = err
        if attempt < len(delays_ms):
            _time.sleep(delays_ms[attempt] / 1000)
    assert last_error is not None
    raise last_error


def _to_iso_z(d: datetime) -> str:
    """JavaScript の Date#toISOString() と同じ文字列。"""
    u = d.astimezone(timezone.utc)
    return u.strftime("%Y-%m-%dT%H:%M:%S.") + f"{u.microsecond // 1000:03d}Z"


def build_emsc_url(now: datetime | None = None) -> str:
    """EMSC の取得 URL を組み立てる (直近24時間、M4.5 以上)。

    地域フィルタは変換側の領分のため、ここでは窓と下限だけを指定する。
    """
    if now is None:
        now = datetime.now(timezone.utc)
    start = now - timedelta(hours=24)
    params = {
        "format": "json",
        "starttime": _to_iso_z(start),
        "endtime": _to_iso_z(now),
        "minmagnitude": "4.5",
        "orderby": "time",
        "limit": "500",
    }
    return f"{EMSC_FDSN_URL}?{urllib.parse.urlencode(params)}"


def fetch_usgs_quakes(*, _request: RequestJson | None = None) -> list[QuakeDraft]:
    """USGS フィードを取得して変換する。"""
    return parse_usgs_quakes(fetch_json_with_retry(USGS_FEED_URL, timeout_ms=15000, _request=_request))


def fetch_emsc_quakes(now: datetime | None = None, *, _request: RequestJson | None = None) -> list[QuakeDraft]:
    """EMSC FDSN を取得して変換する。"""
    return parse_emsc_quakes(fetch_json_with_retry(build_emsc_url(now), timeout_ms=15000, _request=_request))


def _settle_feeds(feeds: list[Callable[[], list[QuakeDraft]]]) -> list[QuakeDraft]:
    """複数フィードの部分成功をまとめる (Node 版 allSettled と同じ作法)。

    片方だけ成功すればその分を取り込み、全滅時のみ最初の例外を
    送出する。形式変更で変換が失敗したフィードも「失敗」として
    数える (判断記録 37)。
    """
    out: list[QuakeDraft] = []
    failures = 0
    first_error: Exception | None = None
    for feed in feeds:
        try:
            out.extend(feed())
        except Exception as err:  # noqa: BLE001 (Node 版も失敗種別を問わず数える)
            failures += 1
            if first_error is None:
                first_error = err
    if failures == len(feeds):
        assert first_error is not None
        raise first_error
    return out


def fetch_bmkg_quakes(*, _request: RequestJson | None = None) -> list[QuakeDraft]:
    """BMKG の2フィード (最新1件 + M5以上の最新15件) を取得して変換する。

    片方だけ成功すればその分を取り込み、両方失敗した場合のみ
    例外にする (片方の障害でインドネシア全体を取りこぼさないため)。
    """
    return _settle_feeds(
        [
            lambda: parse_bmkg_quakes(fetch_json_with_retry(BMKG_RECENT_URL, timeout_ms=15000, _request=_request)),
            lambda: parse_bmkg_quakes(fetch_json_with_retry(BMKG_LATEST_URL, timeout_ms=15000, _request=_request)),
        ]
    )


def _fetch_cwa_json(dataset: str, api_key: str, _request: RequestJson | None = None) -> object:
    """CWA 専用の取得 (ヘッダー認証)。

    キーを URL に付けると、エラー文面経由でキーがログや健康状態
    へ漏れるため、認証は公式が認める HTTP ヘッダー方式
    (Authorization: <授權碼>) を使い、エラーにもキーを含めない。
    リトライ規則は fetch_json_with_retry と同じ。
    """
    request = _request if _request is not None else _request_json
    url = f"{CWA_DATASTORE_URL}/{dataset}?limit=50"
    headers = {"User-Agent": USER_AGENT, "Authorization": api_key, "Accept": "application/json"}
    delays = (1000, 3000)
    last_error: Exception | None = None
    for attempt in range(len(delays) + 1):
        try:
            return request(url, headers, 15.0)
        except Exception as err:  # noqa: BLE001 (Node 版の判定をそのまま写す)
            last_error = err
            retryable = not isinstance(err, HttpError) or err.status >= 500
            if not retryable or attempt == len(delays):
                raise
            _time.sleep(delays[attempt] / 1000)
    assert last_error is not None
    raise last_error


def fetch_cwa_quakes(api_key: str, *, _request: RequestJson | None = None) -> list[QuakeDraft]:
    """CWA の2データセットを取得して変換する。

    片方だけ成功すればその分を取り込み、両方失敗した場合のみ
    例外にする (BMKG と同じ作法)。
    """
    return _settle_feeds(
        [
            lambda: parse_cwa_quakes(_fetch_cwa_json(CWA_DATASET_FELT, api_key, _request)),
            lambda: parse_cwa_quakes(_fetch_cwa_json(CWA_DATASET_SMALL, api_key, _request)),
        ]
    )
