# プロフィール設定 テスト計画・実行記録

変更の追跡: [PR #60](https://github.com/hbsryuryu/mokumoku10m/pull/60)。コメント追記のPR #59をベースに、プロフィール設定の差分をレビューする。

## 対象と合格条件

[プロフィール設定仕様](../product/profile-settings.md)のPRF-01〜08を対象に、本人限定更新、入力制約、保存後の表示反映、失敗時の回復を確認する。全自動ケースが成功し、本人以外の名前・認証ID・ロールが変更されないことを合格条件とする。

| 層 | 対応ケース | 方法 |
|---|---|---|
| API統合 | PRF-02・04・05 | `apps/api/tests/test_profile.py`。一時SQLite・開発用テストセッションで共通の本人更新APIを確認 |
| 既存認証回帰 | Googleの初回設定・再ログイン・共通セッション | `test_google_login.py`・`test_auth_units.py`・`test_dev_login.py` |
| ブラウザ | PRF-01〜03・05〜08 | `apps/web/e2e/profile-settings.cjs`。APIを模擬し、実会員の名前を変更しない |
| 静的確認 | 型・構文・ルート生成・関数目的の説明 | Web型チェック・本番ビルド、追加APIテストのRuff E9/F/I、差分・文書リンク確認 |

ブラウザでは初回表示、変更なし、空白・30/31文字・絵文字、取り消し、キーボード保存、遅延応答中の追加submit、ヘッダー・マイページ・再読み込み反映、通信失敗・422・401・取得失敗の再試行、390px幅のはみ出しを確認する。

## 再実行

```sh
docker compose exec -T api pytest -q tests/test_profile.py tests/test_auth_units.py tests/test_google_login.py tests/test_dev_login.py
docker compose exec -T api pytest -q
docker compose exec -T web npm run typecheck
docker compose exec -T web npm run build
```

ブラウザはローカルAPI・Web起動後、一時配置したPlaywrightとEdgeで実行する（[既存のWeb検証方式](../adr/0011-web-implementation-provisional-decisions.md)）。PowerShellの実行例:

```powershell
$env:NODE_PATH = "$env:TEMP\mokumoku10m-browser-check\node_modules"
node apps/web/e2e/profile-settings.cjs
```

## 実行記録（2026-12-05 JST）

- プロフィール・認証関連: **98 passed**（プロフィール新規16ケースを含む、12.66秒）。
- ブラウザ: **成功**。APIは模擬。実Google認証と実会員の名前変更は実施しない。
- ブラウザ初回はNext.jsのroute announcerも `role=alert` を持つため検査対象が重複。フィールドエラーIDを指定する検査へ修正し、再実行で成功。
- Web型チェック・本番ビルド: **成功**。`/me/profile` のルート生成を確認。
- Ruff: **成功**。コンテナの `/tmp/profile-lint` に一時配置し、追加テストを `--isolated --select E9,F,I` で確認。リポジトリの依存変更なし。
- API全体: **268 passed**（40.47秒）。入札・終了処理の競合を含む。既存のStarlette/AuthlibのHTTPX非推奨警告2件あり。
- 変更文書のリンク・差分チェック: **成功**。起動中の `/me/profile` もHTTP 200を確認。

実Googleでのログインから実データの公開名変更までの通し確認、主要ブラウザ・実スマートフォン・HTTPS stagingの検証は今回の模擬ブラウザ検証と区別する。[認証テスト計画](google-login-test-plan.md)の実Google・公開前確認も引き続き対象とする。
