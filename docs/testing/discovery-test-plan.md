# 商品画像・ウォッチ・入札中一覧の検証記録

変更の追跡: [PR #62](https://github.com/hbsryuryu/mokumoku10m/pull/62)

## 範囲・合格条件

[機能仕様](../product/discovery-features.md)の6つの受け入れ条件を検証する。画像の実体検証・非公開アクセス拒否・版競合、ウォッチの冪等性と本人分離、本人の入札上限の秘匿、画面の回復操作、既存入札の整合性が成立することを合格条件とする。

APIの追加ケースは `apps/api/tests/test_discovery.py`。全テストはconftestが一時SQLiteへ切り替える。migration往復も別の一時DBで行う。

```sh
docker compose exec -T api pytest -q tests/test_discovery.py
docker compose exec -T api pytest -q
docker compose exec -T web npm run typecheck
docker compose exec -T web npm run build
```

## ブラウザ検証の分離

`apps/web/e2e/discovery.cjs` は実APIにテスト会員・出品・入札を作るため、一時DBへ接続したWebを指定する。通常DBへ向けない。既存のPlaywright・Edge検証方式を使い、WEB_URLの明示を必須にする。

今回の環境はAPIを18000、Webを13000のlocalhost専用ポートに起動した。APIのDATABASE_URLは `sqlite:////tmp/discovery-e2e.sqlite3`、Google設定を無効、開発用ログイン有効、終了ジョブ無効。Webはコンテナ内の `/tmp/discovery-web` にソースをコピーし、既存node_modulesを参照、API_ORIGINを `http://host.docker.internal:18000` として起動した。通常のDBとNext.jsキャッシュを共用しない。

```powershell
$env:WEB_URL = 'http://localhost:13000'
$env:NODE_PATH = "$env:TEMP\mokumoku10m-browser-check\node_modules"
node apps/web/e2e/discovery.cjs
```

終了後は検証専用コンテナのみを停止・削除する。一時DB内の検証データはコンテナとともに破棄し、通常DBの会員・出品・入札履歴は変更しない。

## 結果（2026-12-25 JST）

| 確認 | 結果 |
|---|---|
| 新規API・migration | 21ケースを追加。全体テスト内で成功 |
| API全体 | **273 passed**（53.92秒、新イメージでも再実行59.05秒で全件成功）。既存の入札・終了の競合を含む |
| DB移行 | 別DBで0004→head→0004→headを実行し、既存会員の保持を確認 |
| ブラウザ・実API | **成功**。画像付き下書き、追加・削除・公開、非公開画像の拒否、ウォッチ登録・本人分離・絞り込み・解除、本人入札と高値更新、通信失敗と再試行、ログイン案内を確認 |
| 画像失敗からの回復 | **成功**。偽装PNGを拒否し、公開せず下書きを保持、重複作成を抑止、下書き詳細へ復帰 |
| モバイル | Edgeの390px幅で横はみ出しなし。画面も目視確認 |
| 静的確認 | Web型チェック・本番ビルド、変更PythonのRuff E9/F/I、差分・文書リンクを確認 |

Starlette/AuthlibのHTTPXに関する既存の非推奨警告2件あり。実Google認証、実スマートフォン、PostgreSQL、画像を大量保管した負荷・バックアップ性能は今回の検証対象外。本番画像保存先と上限は[ADR-0012](../adr/0012-discovery-mvp-provisional.md)の見直し対象。

通常環境への反映では、SQLite backup APIで非公開volume内にバックアップ後、APIを再作成して0005を適用。通常ポートのヘルスチェック・公開一覧・出品画面・ウォッチ画面・入札中画面のHTTP 200を確認した。一時検証コンテナは削除済み。
