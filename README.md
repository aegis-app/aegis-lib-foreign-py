# aegis-lib-foreign (Python 版)

国外地震 (USGS / EMSC / BMKG / CWA) の取り込みライブラリの
Python 版。Node 版 `aegis-lib-foreign` の移植で、外部の開発者
が自分のプログラムへ解析処理を組み込めるよう、両言語で同じ
挙動を提供する (二言語方針は `https://github.com/aegis-app/aegis-lib-core/blob/main/SPLIT-PLAN.md` 参照)。

日本に影響しうる地域 (千島列島・カムチャツカ・サハリン沖、
台湾、フィリピン、インドネシア) の地震を、各機関の公開データ
から共通フォーマットの地震イベント (kind="quake",
foreign=True) へ変換する。国内地震との統合 (ストアの同一視)
はハブ側の領分で、本パッケージは国外経路の取得と変換だけを
担う。

- 変換 (`convert`): USGS (GeoJSON) / EMSC (FDSN JSON) /
  BMKG (gempaterkini・autogempa) / CWA (有感地震報告
  E-A0015-001・小区域 E-A0016-001) の解釈と、対象地域・下限
  マグニチュードのふるい。CWA は国外ソースで唯一の震度観測
  つきで、観測点 (EqStation の座標つき) まで下書きに積む。
  形式変更で構造が崩れた応答は「正常・0件」に化けさせず
  例外にする (判断記録 37)。ただし CWA の
  `records.Earthquake: []` は構造が保証する正当な0件として
  扱う
- 取得 (`source`): `fetch_usgs_quakes` / `fetch_emsc_quakes`
  / `fetch_bmkg_quakes` / `fetch_cwa_quakes`。BMKG と CWA は
  複数フィードの片方が失敗・形式変更でも健全な片方を
  取り込み、全滅時のみ例外にする。CWA は授權碼 (API キー)
  が必要で、ヘッダー認証しキー未設定なら経路自体を使わない
  (ハブ側の判断)。リトライ規則 (5xx とネットワークエラーの
  み最大3回、待機 1秒→3秒、4xx は即失敗) は Node 版と同一
- 型 (`types`): `QuakeEvent` / `QuakeDraft` と津波の語彙
  (`TSUNAMI_KINDS` / `normalize_tsunami_kind`)。dataclass で
  属性は snake_case、`to_dict()` が Node 版と同一の
  camelCase 辞書を返す

依存: `aegis-lib-core` (Python 版。数値・深さ・座標キーの
共通処理、User-Agent)、Python 標準ライブラリのみ
(Python 3.11+)

## 使い方 (Python)

```python
from aegis_lib_foreign import parse_usgs_quakes, fetch_cwa_quakes

# 変換だけを使う場合 (取得は自前で行う組み込み)
drafts = parse_usgs_quakes(feed_json)
for d in drafts:
    print(d.time, d.hypocenter, d.magnitude)

# 取得ごと使う場合 (CWA は授權碼が必要)
cwa_drafts = fetch_cwa_quakes(api_key)
```

## 使い方 (Node 版・参考)

```ts
import { parseUsgsQuakes, fetchCwaQuakes } from "aegis-lib-foreign";

const drafts = parseUsgsQuakes(await (await fetch(usgsFeedUrl)).json());
const cwaDrafts = await fetchCwaQuakes(process.env.CWA_API_KEY!);
```

## Node 版との契約 (言語間契約テスト)

- フィクスチャ (CWA の実レスポンス) は Node 版と同一のものを
  同梱する
- `tests/fixtures/expected/` は Node 版の変換器 (dist
  ビルド) の出力そのもので、Python 版の出力が完全一致する
  ことを `tests/test_contract.py` で固定している。再生成
  手順: Node 版リポジトリで `npm run build` し、
  `dist/src/convert.js` の `parseCwaQuakes` を実フィクスチャ
  へ通して戻り値を JSON 化し、本フォルダへ置く
- 表現差として意図的に残しているもの: 時刻文字列の解釈は
  ISO 8601 を基本とし、オフセットの無い表記と BMKG の
  "28 Nov 2026 15:30:40" 形 (Tanggal + Jam のフォール
  バック。JavaScript は実行環境のローカル時刻として解釈
  する) は UTC として解釈する。BMKG / CWA の複数フィードは
  Node 版が並行取得、本移植は逐次取得 (返る下書きの集合と
  並びは同一)

## テスト

```sh
python -m unittest discover -s tests   # 35件 (変換23 + 取得10 + 契約2)
```

ローカル開発では未インストールでも回せるよう、テストが兄弟
リポジトリ `aegis-lib-core-py` の src を自動で参照する。配布時は
`pip install ../aegis-lib-core-py` のように依存を導入すること。
