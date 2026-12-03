"""aegis-lib-foreign (Python 版): 国外地震 (USGS / EMSC / BMKG / CWA) の取り込みライブラリ。

Node 版 aegis-lib-foreign の Python 移植。公開 API は Node 版の
index.ts (types / convert / source の全公開) と揃え、同一
フィクスチャに対する出力の一致を契約テストで固定している。
"""

from .convert import (
    FOREIGN_REGIONS,
    ForeignRegion,
    cwa_intensity_to_scale,
    foreign_region_for,
    format_p2p_time,
    parse_bmkg_coord,
    parse_bmkg_quakes,
    parse_cwa_quakes,
    parse_emsc_quakes,
    parse_usgs_quakes,
)
from .source import (
    BMKG_LATEST_URL,
    BMKG_RECENT_URL,
    CWA_DATASET_FELT,
    CWA_DATASET_SMALL,
    CWA_DATASTORE_URL,
    EMSC_FDSN_URL,
    USGS_FEED_URL,
    HttpError,
    build_emsc_url,
    fetch_bmkg_quakes,
    fetch_cwa_quakes,
    fetch_emsc_quakes,
    fetch_json_with_retry,
    fetch_usgs_quakes,
)
from .types import (
    TSUNAMI_KINDS,
    QuakeDraft,
    QuakeEvent,
    QuakeLgArea,
    QuakeLgInfo,
    QuakeLgStation,
    QuakePoint,
    QuakePrefScale,
    normalize_tsunami_kind,
)

__all__ = [
    "BMKG_LATEST_URL",
    "BMKG_RECENT_URL",
    "CWA_DATASET_FELT",
    "CWA_DATASET_SMALL",
    "CWA_DATASTORE_URL",
    "EMSC_FDSN_URL",
    "FOREIGN_REGIONS",
    "TSUNAMI_KINDS",
    "USGS_FEED_URL",
    "ForeignRegion",
    "HttpError",
    "QuakeDraft",
    "QuakeEvent",
    "QuakeLgArea",
    "QuakeLgInfo",
    "QuakeLgStation",
    "QuakePoint",
    "QuakePrefScale",
    "build_emsc_url",
    "cwa_intensity_to_scale",
    "fetch_bmkg_quakes",
    "fetch_cwa_quakes",
    "fetch_emsc_quakes",
    "fetch_json_with_retry",
    "fetch_usgs_quakes",
    "foreign_region_for",
    "format_p2p_time",
    "normalize_tsunami_kind",
    "parse_bmkg_coord",
    "parse_bmkg_quakes",
    "parse_cwa_quakes",
    "parse_emsc_quakes",
    "parse_usgs_quakes",
]

__version__ = "0.1.1"
