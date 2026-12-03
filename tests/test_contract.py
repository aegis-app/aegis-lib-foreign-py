"""契約テスト: Node 版 aegis-lib-foreign との出力一致 (言語間契約)。

tests/fixtures/expected/ は Node 版 (dist ビルド) の変換器を実
フィクスチャへ通して得た出力そのもの。Python 版の出力
(to_dict() の辞書) がこれと完全一致することを固定する。
期待値の再生成は Node 版リポジトリで変換器をビルドし、
parseCwaQuakes を実フィクスチャへ通して戻り値を JSON 化する
(手順は README 参照)。

📌 表現差の扱い:
- フィールド名は Node 版と同じ camelCase (to_dict が変換する)
- 数値は IEEE 754 倍精度で両言語とも同一に往復する。整数は
  Python では int、期待値 JSON では数値として読み、== で一致する
- 観測点の座標が無い点は、Node 版のオブジェクトと同様に
  lat / lon のキー自体を持たない
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_foreign import parse_cwa_quakes

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = FIXTURES / "expected"


def load(base: Path, name: str):
    return json.loads((base / name).read_text(encoding="utf-8"))


class NodeContractTest(unittest.TestCase):
    def test_有感地震報告の全件が_node版と完全一致する(self):
        drafts = parse_cwa_quakes(load(FIXTURES, "cwa-felt.json"))
        actual = [d.to_dict() for d in drafts]
        self.assertEqual(actual, load(EXPECTED, "cwa-felt.json"))

    def test_小区域有感地震報告の全件が_node版と完全一致する(self):
        drafts = parse_cwa_quakes(load(FIXTURES, "cwa-small.json"))
        actual = [d.to_dict() for d in drafts]
        self.assertEqual(actual, load(EXPECTED, "cwa-small.json"))


if __name__ == "__main__":
    unittest.main()
