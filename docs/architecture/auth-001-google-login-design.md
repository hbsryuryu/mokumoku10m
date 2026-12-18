# AUTH-001: Google ログイン（設計）

- 機能ID: AUTH-001
- 状態: 提案中（チーム確認待ち）
- 要件: [`../product/auth-001-google-login.md`](../product/auth-001-google-login.md)
- 作成日: 2026-10-30
- 前提: バックエンドは FastAPI（[ADR-0001](../adr/0001-backend-framework.md)。Hono はサブ候補）。設計自体はフレームワークに依存しない形で書いている。
- Google 側の仕様は、末尾の「付録：Google 側の仕様（2026-10-30 確認）」を参照。

## 方式

**OpenID Connect の Authorization Code Flow をサーバー側で処理する**（`state`・`nonce`・PKCE つき）。

- ブラウザだけで完結する方式（ID トークンをフロントで受け取って使う方式）は採らない。サーバーでトークンを検証し、サーバー側のセッションを発行する。
- 要求するスコープは `openid email profile` のみ。

### Googleログインからセッション発行まで

以下は現在の実装の処理順を示す。Googleによる認証と、アプリ内のログイン状態の管理を分けている。

```mermaid
sequenceDiagram
    autonumber
    actor U as 利用者
    participant W as 画面・ブラウザ
    participant S as FastAPI
    participant G as Google
    participant D as アプリDB
    U->>W: 「Googleでログイン」を押す
    W->>S: GET /api/v1/auth/google/start?return_to=/me
    S->>D: state・ブラウザ照合値のハッシュ、nonce、PKCE verifier、戻り先を保存（有効10分）
    S-->>W: 照合用Cookieを発行し、Googleへ302
    W->>G: 認可要求（state、nonce、PKCE challenge等）
    U->>G: アカウント選択・同意
    G-->>W: 認可コードとstateを付けてサイトへ戻す
    W->>S: GET /api/v1/auth/google/callback
    S->>D: 開始したブラウザを照合し、期限内の認証要求を一回限りで消費
    S->>G: codeとPKCE verifierでトークン交換
    G-->>S: IDトークン
    S->>G: 署名検証用の公開鍵を取得
    G-->>S: 公開鍵
    S->>S: 署名・iss・aud・exp・iat・sub・nonce・email等を検証
    alt 初回ログイン
        S->>D: GoogleのsubでUserとAuthIdentityを作成
    else 登録済み
        S->>D: Googleのsubで既存会員を取得
    end
    S->>S: 利用停止・退会状態を確認
    S->>D: 最終ログイン日時を更新し、以前のブラウザセッションを失効
    S->>D: 新しいセッションのハッシュ・会員ID・期限を保存してコミット
    S-->>W: セッションCookieを発行し、WEB_ORIGINへ302（照合用Cookieは削除）
    alt 公開ニックネームが未設定
        W-->>U: ニックネーム設定画面
        U->>W: 公開ニックネームを入力
        W->>S: PATCH /api/v1/me
        S->>D: 本人の公開ニックネームを保存
        S-->>W: 会員情報
        W-->>U: 元の画面へ戻る
    else 公開ニックネーム設定済み
        W-->>U: 元の画面へ戻る
    end
```

- 図は成功時の流れ。Cookie・state・期限・トークン検証の失敗やGoogle側のキャンセルでは、処理を中断し、新しいセッションを発行しない。停止・退会済み会員にも発行しない。消費済みの認証要求は再利用せず、開始からやり直す。
- 認証開始・callbackにはレート制限を適用し、設定不足・過剰要求はそれぞれ503・429で拒否する。戻り先は安全なサイト内パスと設定済みWEB_ORIGINだけを使用する。
- 画面はNext.jsから `/api/*` をFastAPIへ転送する。GoogleからのcallbackはGOOGLE_REDIRECT_URIに従う。ローカル既定値では画面はlocalhost:3000、callbackはlocalhost:8000で、同じlocalhostのCookieを共有する。
- Googleのパスワードをアプリに送信・保存しない。Googleの氏名・写真を公開プロフィールとして自動保存しない。開発用会員とGoogle会員は同名・同メールでも統合しない。

### ログイン後のAPI呼び出しとログアウト

ログイン後の会員判定はアプリのセッションで行い、操作のたびにGoogleへ問い合わせない。

```mermaid
flowchart TD
    A["会員としてAPIを呼ぶ"] --> B["ブラウザがセッションCookieを送信"]
    B --> C{"Cookieがある？"}
    C -->|いいえ| X["401：ログインが必要"]
    C -->|はい| D["Cookieの値をSHA-256でハッシュ化し、DBのSessionを検索"]
    D --> E{"存在する・期限内・未失効？"}
    E -->|いいえ| X
    E -->|はい| F{"会員が利用可能？"}
    F -->|いいえ| X
    F -->|はい| G["会員を特定し、操作ごとの権限・所有者・状態を検証"]
    G --> H["許可された処理を実行"]
    L["POST /api/v1/auth/logout"] --> M["有効なセッションと会員を確認"]
    M --> N["DBのrevoked_atを設定してコミット"]
    N --> O["ブラウザのセッションCookieを削除"]
    O --> P["古いCookieを再送しても認証不可"]
```

ゲストも使えるAPIでは、無効なセッションをゲストとして扱う。会員専用APIでは401を返す。利用停止・退会は各要求で確認するため、Cookieの期限が残っていても会員として操作できない。ログアウトは対象のアプリセッションを失効させ、Googleアカウント自体のログアウトや全端末の一括ログアウトは行わない。

### DBに残る情報と実装箇所

| テーブル | 保存する情報・用途 |
|---|---|
| User | アプリ会員ID、公開ニックネーム、状態・権限 |
| AuthIdentity | Googleのsubと会員の対応、メール・確認状態、最終ログイン日時 |
| Session | 会員ID、セッション値のハッシュ、発行日時、有効期限、失効日時 |
| OAuthAttempt | 認証途中の一時情報。有効10分、一回限りで消費 |

AuthIdentityの最終ログイン日時は更新される値で、全件の履歴ではない。Sessionには成功時の発行記録が残るが、専用のログイン監査履歴ではない。失効日時は再ログインでも設定されるため、必ずしもログアウト日時を意味しない。ログイン失敗・IPアドレス・使用端末の監査履歴は現在保存していない。

- [Google認証の開始・callback](../../apps/api/app/auth/google.py)
- [セッション作成・照合・Cookie管理](../../apps/api/app/auth/sessions.py)
- [要求ごとの会員判定](../../apps/api/app/auth/deps.py)
- [会員取得・ニックネーム設定・ログアウト](../../apps/api/app/auth/router.py)
- [Next.jsのログイン・初回設定画面](../../apps/web/app/login/page.tsx)

## API

| メソッド・パス | 役割 | 備考 |
|---|---|---|
| `GET /api/v1/auth/google/start` | Google の認可画面へリダイレクト | `return_to` はサイト内のパスだけ許可（オープンリダイレクト対策） |
| `GET /api/v1/auth/google/callback` | Google から戻ってきたときの処理 | `state` 照合、トークン交換・検証、ユーザー作成・ログイン |
| `POST /api/v1/auth/logout` | ログアウト | CSRF 対策が必要 |
| `GET /api/v1/me` | ログイン中のユーザー情報 | 未ログインなら 401 |
| `PATCH /api/v1/me` | ニックネーム設定 | 初回設定と、その後の変更 |

## データモデル

AGENTS.md 4章の `User` / `AuthIdentity` を具体化し、`Session` を追加する。

**`User`**
- `id`
- `display_name`（ニックネーム。初回は未設定）
- `status`（`active` / `suspended`）
- `role`（`member` / `admin`）
- `created_at`、`updated_at`

**`AuthIdentity`**
- `id`、`user_id`
- `provider`（`'google'`）
- `provider_subject`（Google の `sub`）
- `email`、`email_verified`（ログインのたびに最新の値で更新）
- `created_at`、`last_login_at`
- 制約：**`(provider, provider_subject)` にユニーク制約**（同時に初回ログインしても、ユーザーが重複して作られない）

**`Session`**
- `id`
- `token_hash`（セッション ID の**ハッシュ値**を保存し、生の値は保存しない）
- `user_id`、`expires_at`、`revoked_at`、`created_at`
- `user_agent` などは必要最小限（個人情報の扱いに注意）

## セッション・Cookie

- セッション ID：暗号論的乱数で256ビット以上
- Cookie の属性：`HttpOnly`・`Secure`・`SameSite=Lax`・`Path=/`。`__Host-` 接頭辞を使う
  - `SameSite=Lax` にするのは、Google からのリダイレクト（トップレベルの GET）でも Cookie を送るため
- ログインのたびに新しいセッション ID を発行する（セッション固定攻撃の対策）
- ログアウト時は対象の `Session.revoked_at` を設定する。利用停止・退会は各要求で会員状態を確認し、セッションが残っていても認証を拒否する
- 有効期限：未決（要件の未決事項を参照）

## 検証・セキュリティ

**ID トークンの検証**
- 署名・`aud`（自分のクライアント ID）・`exp` は、ライブラリで検証する
- `iss` は `https://accounts.google.com` または `accounts.google.com` であることを確認する
  - ライブラリによっては `iss` を確認しないものがある（例：Python の `verify_oauth2_token`）。その場合は自分でチェックする
- `nonce` が一時保存した値と一致することを確認する
- `email_verified` が `true` であることを確認する

**その他**
- ユーザーの識別には `sub` を使い、`email` は使わない。Google Workspace の組織を判定する場合は、メールのドメインではなく `hd` クレームを使う
- `state`・`nonce`・`code_verifier` は短い有効期限で一時保存し、1回使ったら破棄する
- エラー画面に、内部の詳細（例外メッセージやトークンの中身）を出さない
- 環境変数：`GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET`、`GOOGLE_REDIRECT_URI`。リダイレクト URI は環境ごと（local / staging / production）に Google Cloud Console へ登録する

## ライブラリ候補

| バックエンド | 候補 | 備考 |
|---|---|---|
| **FastAPI（採用）** | Authlib | 未検証。導入時に保守状況とライセンスを確認する（AGENTS.md 11章 7）。`google-auth` の `verify_oauth2_token` を使う場合は `iss` を自前で確認する |
| Hono（サブ候補） | `@hono/oauth-providers`、Auth.js（`@hono/auth-js`）、`arctic` | 未検証。Hono を採用する場合のみ検討 |

## 現在の静的プロトタイプへの影響

- `index.html` のログインダイアログは、デモ用の案内のままにする。
- バックエンドがないと ID トークンを安全に検証できないため、本物の Google ログインはバックエンドの導入後に実装する。
- 導入時は、コード側に `Feature AUTH-001: ...` コメントを付ける。

## テストケース

| # | 種類 | 内容 | 期待結果 |
|---|---|---|---|
| T-01 | 統合 | 新しい Google アカウントでコールバック | `User`・`AuthIdentity`・`Session` が作成され、ニックネーム設定へリダイレクトされる |
| T-02 | 統合 | 既存のアカウントで再ログイン | 新しい `User` は作られず、既存の `User` に新しいセッションが作られる |
| T-03 | 統合 | 同じ `sub` で同時に初回コールバックを2回 | `User` は1件だけ作られる（ユニーク制約） |
| T-04 | 統合 | `sub` は同じでメールアドレスだけ変わったアカウント | 同じユーザーとしてログインし、`email` が更新される |
| T-05 | セキュリティ | `state` が一致しない／ない | 拒否され、セッションは作られない |
| T-06 | セキュリティ | `aud` が別のクライアント ID の ID トークン | 拒否される |
| T-07 | セキュリティ | `iss` が不正、または期限切れ（`exp`）の ID トークン | 拒否される |
| T-08 | セキュリティ | `nonce` が一致しない | 拒否される |
| T-09 | セキュリティ | `email_verified = false` | 拒否され、理由が表示される |
| T-10 | セキュリティ | `return_to=https://evil.example` | サイト外へはリダイレクトせず、トップへ戻す |
| T-11 | 統合 | 利用停止ユーザーでログイン | セッションは作られず、理由が表示される |
| T-12 | 統合 | ログイン中に利用停止にする | 次のリクエストから未ログイン扱いになる |
| T-13 | 統合 | ログアウト後に、古いセッション Cookie を使う | 401 になる |
| T-14 | セキュリティ | 別サイトからの `POST /api/v1/auth/logout`（CSRF） | 拒否される |
| T-15 | E2E | Google の画面でキャンセル（`error=access_denied`） | ログイン前の画面に戻り、案内メッセージが表示される |
| T-16 | セキュリティ | ログの確認 | ID トークン・認可コード・セッション ID がログに出ていない |
| T-17 | 統合 | ログインの開始を短時間に大量に実行 | レート制限で 429 になる |

## 付録：Google 側の仕様（2026-10-30 確認）

仕様やプランは変わることがあるので、実装時に再確認すること。

| 項目 | 内容 | 出典 |
|---|---|---|
| `iss` | `https://accounts.google.com` または `accounts.google.com` | [Verify the Google ID token](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token) |
| `aud` | 自分のアプリのクライアント ID と一致すること | 同上 |
| `exp` | 有効期限が過ぎていないこと | 同上 |
| ライブラリの検証範囲 | Node.js の `verifyIdToken` は署名・`aud`・`iss`・`exp` を検証する。Python の `verify_oauth2_token` は署名・`aud`・`exp` だけで、`iss` は自分で確認する | 同上 |
| `sub` | Google アカウント間で一意で、再利用されない。主キーに使う | [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) |
| `email` | このアカウントに固有とは限らず、変わることもある。主キーには使わない | 同上 |
| `email` / `email_verified` | `email` スコープを要求したときだけ含まれる。tokeninfo エンドポイントでは `email_verified` が文字列 `"true"` / `"false"` で返る | 同上 / [Reference](https://developers.google.com/identity/openid-connect/reference) |
| Workspace の判定 | メールのドメインではなく `hd` クレームを使う | 同上 |
| 「テスト中」の制限 | テストユーザーは最大100人 | [Manage App Audience](https://support.google.com/cloud/answer/15549945?hl=en) |
| 上の制限の例外 | `userinfo.email` / `userinfo.profile` / `openid` だけを要求するアプリ（Sign in with Google）は、テストユーザーの登録不要・7日失効の対象外。ほかのスコープを要求すると例外にならない | 同上 |
| 更新トークン | 「テスト中」かつ外部ユーザーのアプリでは7日で失効する（基本のスコープだけなら対象外）。1アカウント・1クライアントあたり100個まで | [Using OAuth 2.0](https://developers.google.com/identity/protocols/oauth2) |
| 公開・審査 | 「本番環境」にするには、名前やロゴの表示のために審査が必要になる場合がある | [OAuth app state overview](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview) |


## AUTH-001の実装詳細

- OAuth認可コード交換はAuthlib（1.7以上2未満、BSD-3-Clause）、HTTP通信はHTTPX、JWT検証はjoserfcを使用する。独自JWT検証を避け、既存セッションの仕組みを再利用する。Authlib/HTTPXの互換性・更新時のテストを保守対象とする。
- Googleの認可・トークン・JWKSの取得先は固定する。署名アルゴリズムはRS256のみ許可し、iss・aud・exp・iat・sub・nonce・emailを必須検証。email_verifiedは真偽値trueのみ許可し、複数audience時のazpも確認する。
- stateのSHA-256、ブラウザ照合用乱数のSHA-256、nonce、PKCE verifier、サイト内の戻り先、有効期限をOAuthAttemptに保存する。期限は10分。ブラウザにはHttpOnly/SameSite=Laxの照合Cookieだけを保存し、本番はSecure・__Host-接頭辞を付ける。
- callbackはブラウザを照合後、期限内の要求を条件付きDELETEしてコミットする。削除件数1件だけが続行でき、ネットワーク処理の前に一回限りの消費を確定する。キャンセル・失敗時も再利用できず、開始操作からやり直す。期限切れの行は次の開始操作で削除する。
- Googleのsubだけで会員を識別する。同時初回作成はAuthIdentity一意制約とSAVEPOINTで重複・孤立会員を防ぐ。メール一致による統合は行わない。
- 初回User.display_nameはnullとし、Next.jsの `/login?setup=1` でニックネームを設定する。`PATCH /api/v1/me` はログイン必須、前後空白を除いて1〜30文字。Googleの氏名・写真を保存しない。
- Googleログイン時も既存と同じアプリセッションを発行し、ブラウザの以前のセッションを失効する。有効期間は既存のSESSION_TTL_HOURS（仮値720時間）のままで、正式な期限の未決事項は維持する。
- 戻り先オリジンはWEB_ORIGINの固定値。任意のHostやX-Forwarded-Hostから構成しない。callbackのホストと画面のホストは一致させ、本番はHTTPSのみ許可する。
- 認証の開始・callbackは接続元ごとに合計20回/分を上限とする。現在は単一APIプロセス内の制限であり、複数プロセス・本番では共有ストアまたは信頼できる入口で制限を設計する。
- Google認証有効時は環境を問わず更新要求のOriginを確認する。uvicornのGoogle認証アクセスログはクエリを削除し、認可コード・state・トークンを記録しない。
- 状態確認は `GET /api/v1/auth/options`（Google・開発用ログインの有効/無効のみ、no-store）。Google障害・拒否は固定のエラー種別で画面に戻し、例外本文を返さない。

この節は実装上の選択を記録する。文書のチーム確認待ち状態や、未決の運用事項を採用済みへ変更するものではない。
