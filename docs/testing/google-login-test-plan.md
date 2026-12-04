# Googleログイン テスト計画・実行記録

## 目的と根拠

AUTH-001の初回登録、再ログイン、セッション維持・失効、停止・退会拒否、失敗時の安全性を確認する。
根拠は[要件](../product/auth-001-google-login.md)、[設計](../architecture/auth-001-google-login-design.md)、[ADR-0005](../adr/0005-google-only-authentication.md)。仕様の未決事項はこの計画で確定しない。セッション時間は設定値に対して確認する。

## 範囲と合格条件

単体テストはHTTP・実DB・Googleへの通信を使わず、時刻とDBの応答を模擬して判断を確認する。統合テストはAPIと一時SQLiteを使い、Google通信だけを模擬する。署名検証はテスト用鍵で実行する。
必須の自動テストがすべて成功し、会員の取り違え、認証回避、秘密漏えいがないことをローカル自動検証の合格条件とする。未実施の手動・公開前確認は自動テスト成功と区別する。

| ID | 優先度・層 | 条件・手順 | 期待結果・対応 |
|---|---|---|---|
| U01 | 高・単体 | 固定時刻に対し期限の1マイクロ秒前・同時・後、失効済み、該当なし | 期限前のみ有効。test_auth_units.py |
| U02 | 中・単体 | 戻り先の正常値、外部URL、制御文字、長すぎる値、login/APIパス | 安全なサイト内パスのみ保持。test_auth_units.py |
| U03 | 中・単体 | ニックネームの1・30・31文字、空白、型不正、項目欠落 | trim後1〜30文字のみ許可。test_auth_units.py |
| I01 | 高・統合 | 初回登録、同一subで再ログイン・メール変更、異なるsubで同メール | 会員重複・メール一致による統合なし。test_google_login.py |
| I02 | 高・統合 | 不正署名・iss・aud・exp・nonce・azp、必須項目欠落、未来iat、sub/emailの型・長さ不正 | 会員・セッション発行なし。test_google_login.py |
| I03 | 高・統合 | state/ブラウザ不一致、認証要求の期限直前・同時・後、再送、同一callback同時送信 | 有効な要求を一度だけ消費。test_google_login.py |
| I04 | 高・統合 | 停止・退会後の既存セッション利用とGoogle再ログイン | いずれも拒否。test_google_login.py |
| I05 | 高・統合 | ログアウト後の旧Cookie、期限切れ、未ログイン | 会員専用APIは401。test_dev_login.pyの共通セッション確認 |
| I06 | 高・統合 | キャンセル・外部処理例外、不正Origin、レート超過、callbackログ | 安全なエラー、403/429、秘密の秘匿。test_google_login.py |
| B01 | 中・ブラウザ | Google遷移の捕捉、初回設定・キャンセル表示を模擬 | PKCE・Cookie・画面操作が正しい。apps/web/e2e/google-login.cjs |
| M01 | 高・実Google手動 | 専用アカウントAで初回登録→更新→ログアウト→戻る→再ログイン、アカウントBでログイン | 本人の会員情報、重複なし、ログアウト後の会員操作拒否、A/B分離 |
| P01 | 公開前 | stagingのHTTPS・公開URL認証往復、Cookie発行/削除属性、プロキシログ、主要PC/スマホとキーボード操作 | Cookie保護・秘密秘匿・操作可能性を実環境で確認 |

## 実施順序・環境・データ

1. 計画を記録し、高優先の不足ケースと判断処理の単体テストを追加する。
2. Dockerのapiコンテナで認証テストを実行し、失敗時は原因を調査して再実行する。
3. API全体の回帰テストとWeb型チェックを行う。
4. 実行件数・結果・残課題を以下に記録する。

```sh
docker compose exec -T api pytest -q tests/test_auth_units.py tests/test_google_login.py tests/test_dev_login.py
docker compose exec -T api pytest -q
docker compose exec -T web npm run typecheck
```

conftest.pyがDB接続を一時ディレクトリのSQLiteに切り替え、Alembicでテーブルを作成する。開発DB・実会員は変更しない。実Googleのパスワード入力・同意は本人が行い、M01は専用テストアカウント2つを使う。トークン・Cookieの値・メールを結果記録に貼らない。

## 今回の実行記録

- 実施日: 2026-12-04
- API認証: **82 passed**（11.15秒）。U01〜U03、I01〜I06の対応テストを実行。
- API全体: **252 passed**（35.20秒）。上記認証テストを含む回帰確認。
- Web: `npm run typecheck` 成功。
- Lint: 一時配置済みRuffで追加・変更したテストを `--isolated --select E9,F,I` により検証し成功。
- 警告: Starlette・AuthlibのHTTPX利用に関する非推奨警告2件。テスト失敗なし。
- ローカルPythonにpytestがないため、既存の稼働Dockerコンテナで実行。新規依存の追加なし。
- B01: **成功**。既存の一時PlaywrightとEdgeで `apps/web/e2e/google-login.cjs` を実行。Google遷移・PKCE・HttpOnly照合Cookie、模擬会員のニックネーム保存、キャンセル表示、JSエラーなしを確認。実Googleの認証・同意は未実施。認証開始により開発DBには期限付きOAuthAttemptのみ作成され、会員・セッションは作成しない。
- ブラウザ再実行（PowerShell）: `$env:NODE_PATH = "$env:TEMP\mokumoku10m-browser-check\node_modules"; node apps/web/e2e/google-login.cjs`。この一時依存がない環境では[運用手順](../runbooks/google-login.md)に従いPlaywrightと対応ブラウザを準備する。
- M01・P01: **未実施**。実Googleアカウント2つでの確認とstaging HTTPSでの公開前確認が残る。これらの完了前に本番公開可とは判定しない。

## 継続確認

Googleの通信タイムアウト・公開鍵取得失敗・IDトークン欠落の個別ケース、本番Cookieヘッダーの自動検証、レート制限解除と接続元分離、別々の認証要求で同一subが同時初回登録する競合は追加対象。一般的な例外や同一callbackの競合で代替済みとは扱わない。

## 変更の追跡

- 計画・テスト追加・実行結果・認証図解: [PR #58](https://github.com/hbsryuryu/mokumoku10m/pull/58)
- ブランチ: `chore/google-login-test-plan`
- レビューとマージ状況は上記PRで追跡する。
