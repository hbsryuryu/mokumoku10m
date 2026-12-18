# データフローとUML

この文書は、画面の操作がどの関数を通り、どのデータを読み書きするかを示す。2026-12-18時点の作業ツリーの実装を図示したもので、新しい業務仕様を決めるものではない。

シーケンス図は処理順序、状態遷移図は状態の変化を示すUML。データフロー図と[ER図](domain-model.md#er-図)は、データの移動・保存先・関連を補うために併用する。Mermaid対応のMarkdownプレビューで表示できる。

| 知りたいこと | 図 |
|---|---|
| 画面・API・Google・DBの関係 | [全体のデータフロー](#全体のデータフロー) |
| 保存するデータと関連 | [データの保存先](#データの保存先)、[ER図](domain-model.md#er-図) |
| Google認証とアプリセッションの境界 | [認証](#認証のシーケンス図) |
| 名前変更の保存と表示反映 | [プロフィール](#プロフィール更新のシーケンス図) |
| 下書きから公開まで | [出品](#出品と公開のシーケンス図) |
| 入札の再送・自動入札・即決 | [入札](#入札のシーケンス図) |
| 締切後の落札・取引作成 | [終了](#終了と落札確定のシーケンス図) |
| 開催状態の変化 | [状態遷移](#オークションの状態遷移図) |

## 全体のデータフロー

```mermaid
flowchart LR
    U["利用者のブラウザ"]
    G["Google OIDC"]
    subgraph APP["アプリケーション"]
        W["Next.js / apps/web"]
        A["FastAPI / apps/api"]
        J["APIプロセス内の終了ジョブ"]
        D[("SQLite / SQLAlchemy")]
    end
    U -->|"画面URL・操作・Cookie"| W
    W -->|"HTML・画面データ"| U
    W -->|"更新系: rewritesでAPI転送 / 取得系: serverFetch等"| A
    A -->|"JSON・HTTP状態・Set-Cookie"| W
    U -->|"Googleの認証・同意画面"| G
    G -->|"code・stateを付けてブラウザをcallbackへ戻す"| U
    U -->|"callback: 設定済みURIへ"| A
    A -->|"認可コードとPKCE verifierで交換 / 公開鍵取得"| G
    G -->|"IDトークン / 公開鍵"| A
    A -->|"認証・会員・出品・入札・取引の読書き"| D
    D -->|"DB結果"| A
    J -->|"終了候補検索・ロック・落札確定"| D
    D -->|"入札履歴・最新状態"| J
```

- ブラウザの通常操作は同一Originの `/api/*` からNext.jsを通ってFastAPIへ届く。Server Componentsは `serverFetch()` でブラウザのCookieを引き継ぎ、FastAPIへ直接取得する。
- Googleへのリダイレクトは認証開始APIの応答で行う。callbackは `GOOGLE_REDIRECT_URI` に従い、ローカル既定ではAPIの8000番ポートへ直接戻る。成功後は `WEB_ORIGIN` の画面へ戻す。
- DBは1つで、図の終了ジョブは別マイクロサービスではない。定期処理は設定間隔でAPI内から起動し、手動実行も可能。
- 図は現在の経路に限定する。決済・配送連携・通知Outbox・画像ストレージ等の将来構成や、旧静的デモの経路は含めない。

## データの保存先

| データ | 保存先 | 画面・APIとの関係 |
|---|---|---|
| 公開ニックネーム・状態・ロール | `User` | `/me`、プロフィール設定、出品者表示 |
| Googleのsub・メール確認状態・最終ログイン時刻 | `AuthIdentity` | `(provider, provider_subject)` で会員を識別。公開プロフィールへメールを返さない |
| 認証途中のstate等 | `OAuthAttempt` | state・ブラウザ照合値はハッシュ化。nonce・PKCE verifier・戻り先を10分期限で保持し、callbackで消費 |
| ログイン状態 | ブラウザのHttpOnly Cookieと `Session` | 生トークンはCookie、DBはハッシュ・会員ID・期限・失効日時 |
| カテゴリと出品条件 | `Category`・`Listing` | 下書き編集・公開・検索。更新競合は `version` で検出 |
| 開催状態・価格集計・締切 | `Auction` | 入札・延長・終了のたびにサーバー側で更新 |
| 最高入札額と受付順 | `Bid` | 受付済み履歴。価格計算の根拠。最高入札額は本人以外へ公開しない |
| 入札の再送結果 | `BidRequest` | 会員・Auction・キーの組で初回のHTTP状態と本文を再利用 |
| 落札金額と商品・送料条件の写し | `Order` | 1 Auctionに最大1件。`/me/orders` は落札者・出品者本人だけに返す |

金額は整数JPY、日時はDBでUTC・画面でJST。列と制約は[DB設計](database-schema.md)、関連と多重度は[ER図](domain-model.md#er-図)を参照。

## 認証のシーケンス図

```mermaid
sequenceDiagram
    actor U as 利用者
    participant W as ブラウザ / Next.js
    participant A as auth/google.py
    participant G as Google
    participant D as DB
    U->>W: Googleでログイン
    W->>A: GET /api/v1/auth/google/start
    A->>A: start(): 設定・レート・戻り先の検証
    A->>D: OAuthAttempt作成・commit
    A-->>W: 照合Cookie・Googleへ302
    W->>G: state・nonce・PKCE challenge付き認証要求
    G-->>W: 認証・同意後、code・state付きcallbackへ
    W->>A: GET /api/v1/auth/google/callback
    A->>D: callback(): state・ブラウザ照合後、期限内の要求をDELETE
    A->>D: 消費をcommit（1件だけ成功）
    A->>G: exchange_and_verify(): codeとverifierを交換・公開鍵取得
    G-->>A: IDトークン・公開鍵
    A->>A: 署名・issuer・audience・期限・nonce・メール確認を検証
    A->>D: google_member(): subで会員取得、初回は作成
    A->>D: 有効会員か確認・旧ブラウザセッション失効・create_session()
    A->>D: 会員情報とセッションをcommit
    A-->>W: セッションCookie・画面へ302・照合Cookie削除
    alt 公開ニックネーム未設定
        W-->>U: 初回の公開ニックネーム設定
    else 設定済み
        W-->>U: 認証前のサイト内画面
    end
```

成功経路の図。state・Cookie・期限・署名等の不正やキャンセルはログイン完了に進まない。失敗時のロールバックでも、先にcommitした認証要求の消費は戻さず再利用を防ぐ。停止・退会会員には新セッションを発行しない。詳細は[認証設計](auth-001-google-login-design.md)を参照。

ログイン後はGoogleへ毎回問い合わせず、`get_current_session()` → `find_valid_session()` でCookieのハッシュ・期限・失効・会員状態を確認し、`get_current_user()` が本人を返す。ログアウトは対象Sessionの `revoked_at` を保存してCookieを削除する。開発用ログインはGoogle認証を省略するローカル専用の別入口で、アプリセッションの照合は共通。

## プロフィール更新のシーケンス図

```mermaid
sequenceDiagram
    actor U as 会員
    participant W as /me/profile
    participant A as auth/router.py
    participant D as DB
    W->>A: GET /api/v1/me（Cookie付き）
    A->>D: セッションと有効会員を確認
    A-->>W: id・displayName・role
    U->>W: 公開ニックネームを編集・保存
    W->>W: 空白除去・1〜30文字・変更有無・送信中を確認
    W->>A: PATCH /api/v1/me（displayNameのみ）
    A->>D: get_current_user(): セッションから本人を特定
    A->>A: NicknameRequest: サーバーでも入力検証
    A->>D: update_me(): 本人のdisplay_name更新・commit
    A-->>W: 更新済み本人情報
    W->>W: 入力値と保存成功を表示
    W->>A: MeProvider.refresh(): GET /api/v1/me
    A-->>W: 最新の本人情報
    W-->>U: ヘッダー・マイページへ反映
```

ユーザーIDを入力から選ばせず、Googleのsubや出品・入札の紐づけは変更しない。401はログイン案内、422は入力エラー、通信失敗は入力を保持して手動再試行とする。[プロフィール仕様](../product/profile-settings.md)を参照。

## 出品と公開のシーケンス図

```mermaid
sequenceDiagram
    actor U as 出品者
    participant W as /sell
    participant A as listings/router.py
    participant S as listings/service.py
    participant D as DB
    U->>W: 商品情報・価格・送料条件を入力
    W->>A: POST /api/v1/listings
    A->>A: 認証済み本人・入力モデルを検証
    A->>S: create_listing(db, user, body)
    S->>D: 公開名・カテゴリ確認後、Listingをdraftで作成・commit
    S-->>W: 出品IDとversionを含む詳細
    opt 公開する場合
        W->>A: POST /api/v1/listings/{id}/publish（expectedVersion）
        A->>S: publish_listing()
        S->>D: 本人の下書き取得・version一致の条件付き更新
        S->>D: Listingをpublished、Auctionをactiveで作成
        Note over S,D: 出品条件をAuctionへコピー、開始時刻と終了時刻を設定
        S->>D: 公開と開催開始を同じcommitで確定
        S-->>W: 最新の出品・開催情報
    end
    W-->>U: 商品詳細へ移動
```

下書き作成と公開は別リクエスト・別commit。公開失敗時に下書きまで消すものではない。版不一致は409、他人の出品は404。公開後の編集は現行の `update_draft()` では拒否する。[出品API](../api/listings.md)を参照。

## 入札のシーケンス図

```mermaid
sequenceDiagram
    actor U as 入札者
    participant W as AuctionPanel / BidForm
    participant A as bids/router.py
    participant S as bids/service.py
    participant P as bids/pricing.py
    participant D as DB
    U->>W: 最高入札額を入力・確認・確定
    W->>A: POST /listings/{id}/bids（amountYen・Idempotency-Key）
    Note over W,A: APIパスの接頭辞は /api/v1
    A->>A: 認証・金額の型・キー形式を検証
    A->>S: place_bid()
    S->>D: 閲覧可能な対象を特定、lock_auction_with_listing()
    S->>D: 同一会員・Auction・キーのBidRequestを検索
    alt 再送記録あり
        S->>S: 本文ハッシュを比較
        S-->>W: 同じ本文なら保存済み応答、異なれば409
    else 初回要求
        S->>S: _evaluate(): ロック後の状態・締切・本人入札・上限を確認
        alt 業務上の拒否
            S->>D: 拒否結果をBidRequestへ保存
        else 即決条件を満たす
            S->>D: _buyout(): Bid追記・Auction/Listing終了・Order作成
            S->>D: 成功結果をBidRequestへ保存
        else 通常の入札
            S->>P: compute_price()・minimum_bid_for()
            P-->>S: 最低額・価格・最高額入札者
            S->>D: Bid追記、価格集計・必要な自動延長を更新
            S->>D: 成功結果をBidRequestへ保存
        end
        S->>D: 入札結果・関連更新を同じcommitで確定
        S-->>W: HTTP状態と結果（leading / outbid / won等）
    end
    W-->>U: 受付結果・最新価格・締切を表示
```

再送経路ではロックをrollbackで解放して保存済み結果を返す。図の通常入札には最低額未満の拒否もあり、実際は計算後に拒否結果の保存へ進む。対象不存在・認証失敗・入力形式不正など、受付処理前のエラーはBidRequestへ保存しない。

SQLiteでは `BEGIN IMMEDIATE` によりDB全体の書込みを直列化する。PostgreSQLの行ロックとは粒度が異なる。通信成否が不明なときは同じキー・同じ本文で再送する。ロック下でGoogle等の外部通信は行わない。[入札API](../api/bids.md)、[トランザクション設計](auction-bid-transaction.md)を参照。

## 終了と落札確定のシーケンス図

```mermaid
sequenceDiagram
    participant J as jobs/finalize.py
    participant S as auctions/service.py
    participant P as bids/pricing.py
    participant D as DB
    J->>S: run_once() → finalize_due_auctions()
    S->>D: due_auction_ids(): 終了候補を取得
    loop 候補ごとに処理
        S->>D: finalize_auction(): 入札と共通のロック・最新状態取得
        S->>S: ロック後の現在時刻・状態を再確認
        alt 既に終了・キャンセル済み、または締切前
            S->>D: rollback・新しいOrderを作らない
        else 運営停止中で締切到来
            S->>D: Auction/Listingをcancelledにしてcommit
        else 通常の締切到来
            S->>D: _close(): Auction/Listing終了、Bid履歴を取得
            S->>P: _settle()からcompute_price()
            P-->>S: 落札者と現在価格、または入札なし
            opt 落札者あり
                S->>D: Orderへ金額・商品・送料条件のスナップショットを作成
            end
            S->>D: 終了状態とOrderを同じcommitで確定
        end
    end
    Note over J,D: 1件失敗時はrollbackし、他の候補は継続。次回に再試行
```

`Order.auction_id` の一意制約とロックで重複作成を防ぐ。出品者の早期終了APIは `end_early()` から同じロック・`_close()`・`_settle()` を利用する。締切後の早期終了要求では通常終了を確定し、早期終了要求自体は409になる。

通常の出品詳細取得は終了ジョブを直接実行しない。未確定でも締切に達した入札は拒否し、検索では締切到来分を除外する。締切表示とDBの終了状態・Order作成の間に、定期ジョブの実行まで差が生じる場合がある。Order作成後に決済が自動完了する経路は図に含めない。[終了API](../api/auctions.md)を参照。

## オークションの状態遷移図

```mermaid
stateDiagram-v2
    [*] --> active: 出品公開でAuction作成
    active --> active: 通常入札・価格更新・条件に合えば自動延長
    active --> ended: 締切到来をロック下で確定 / expired
    active --> ended: 出品者が早期終了 / early_end
    active --> ended: 即決条件を満たす入札 / buyout
    active --> cancelled: 入札なしで出品者が取り下げ
    state "suspended（DBに停止状態がある場合）" as suspended
    suspended --> suspended: 締切前は停止を維持
    suspended --> cancelled: 締切到来の終了処理
    ended --> [*]
    cancelled --> [*]
```

対象は `Auction.status`。Listingは別に下書き `draft` を持つが、Auctionは公開時に初めて作る。`ended` のうち落札者ありならOrderを作成し、入札なしでは作成しない。`cancelled` はOrderを作らない。図の終端はデータの削除を意味しない。

停止状態を検知する処理は存在するが、この図は運営者向けの停止・解除APIが利用可能であることを意味しない。終了後の取引・決済・配送の状態遷移は別の仕様対象とする。

## コードの入口

| 対象 | 実装 |
|---|---|
| API登録・定期ジョブ起動 | [main.py](../../apps/api/app/main.py) |
| ブラウザAPI・サーバー側取得 | [api-client.ts](../../apps/web/lib/api-client.ts)、[api-server.ts](../../apps/web/lib/api-server.ts) |
| Google認証・セッション照合 | [google.py](../../apps/api/app/auth/google.py)、[deps.py](../../apps/api/app/auth/deps.py)、[sessions.py](../../apps/api/app/auth/sessions.py) |
| プロフィール | [設定画面](../../apps/web/app/me/profile/page.tsx)、[会員API](../../apps/api/app/auth/router.py) |
| 出品 | [router.py](../../apps/api/app/listings/router.py)、[service.py](../../apps/api/app/listings/service.py) |
| 入札・価格計算 | [service.py](../../apps/api/app/bids/service.py)、[pricing.py](../../apps/api/app/bids/pricing.py)、[画面](../../apps/web/components/AuctionPanel.tsx) |
| ロック・終了・取引一覧 | [locking.py](../../apps/api/app/locking.py)、[終了サービス](../../apps/api/app/auctions/service.py)、[終了ジョブ](../../apps/api/app/jobs/finalize.py)、[API](../../apps/api/app/auctions/router.py) |
