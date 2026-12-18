# ドメインモデル

> テーブル・列・制約の具体的な設計は [`database-schema.md`](database-schema.md) を参照。

> 出典: AGENTS.md 4章。下表は将来の領域も含む。末尾のER図は現在の実装モデルを対象とする。

| エンティティ | 概要 |
|---|---|
| `User` | 公開プロフィール、ステータス、権限 |
| `AuthIdentity` | 認証 ID・認証プロバイダー（Google の `sub` を `(provider, provider_subject)` で一意に保存。[AUTH-001](auth-001-google-login-design.md)） |
| `Listing` | 出品商品と公開状態 |
| `ListingImage` | 画像の参照、表示順 |
| `Category` | 商品カテゴリ |
| `Auction` | 開始時刻、終了時刻（自動延長で更新）、開始価格、即決価格（任意）、自動延長の有無、状態（[ADR-0007](../adr/0007-align-with-yahoo-auctions.md)） |
| `Bid` | 入札者、最高入札額（本人以外に非公開）、入札日時、受付順、受付結果 |
| `WatchlistItem` | ユーザーと出品の対応 |
| `Order` | 落札後の取引（購入者、出品者、確定金額、手数料率・手数料額、進行状態） |
| `Payment` | 外部決済の識別子、決済状態、金額 |
| `Shipment` | 発送方法、追跡情報、発送状態 |
| `Notification` | 通知先、種類、既読状態 |
| `Report` | 通報対象、理由、審査結果 |
| `AuditLog` | 管理操作・重要な状態変化の記録 |
| `Session` | ログインセッション（ID のハッシュ値、有効期限、無効化日時。[AUTH-001](auth-001-google-login-design.md)） |

## 共通ルール

- 金額は **整数の日本円** で保存し、浮動小数点を使わない。
- 日時は DB では UTC、画面では JST で表示する。
- 取引時点のタイトル・説明・送料条件などは `Order` にスナップショットを保持する。

## ER 図

2026-12-18時点の `apps/api/app/models/` に基づく、主要な列と関連。`PK` は主キー、`FK` は外部キー、`UK` は単一列の一意制約。列は抜粋し、細かな制約は[DB設計](database-schema.md)と実装モデルを参照する。

```mermaid
erDiagram
    User ||--o{ AuthIdentity : identities
    User ||--o{ Session : sessions
    User ||--o{ Listing : seller
    Category ||--o{ Listing : category
    Listing ||--o| Auction : auction
    User o|--o{ Auction : highest_bidder
    Auction ||--o{ Bid : history
    User ||--o{ Bid : bidder
    Auction ||--o{ BidRequest : requests
    User ||--o{ BidRequest : requester
    Bid o|--o{ BidRequest : accepted_bid
    Auction ||--o| Order : settlement
    Listing ||--o{ Order : listing_reference
    User ||--o{ Order : buyer
    User ||--o{ Order : seller

    User {
        int id PK
        string display_name "初回はnull"
        string status
        string role
    }
    AuthIdentity {
        int id PK
        int user_id FK
        string provider
        string provider_subject "Googleはsub"
        string email
        boolean email_verified
        datetime last_login_at
    }
    Session {
        int id PK
        int user_id FK
        string token_hash UK
        datetime expires_at
        datetime revoked_at "失効前はnull"
    }
    OAuthAttempt {
        string state_hash PK
        string browser_hash
        string nonce
        string verifier
        string return_path
        datetime expires_at
    }
    Category {
        int id PK
        string name UK
        int sort_order
    }
    Listing {
        int id PK
        int seller_id FK
        int category_id FK
        string status
        int version
        string title
        int start_price
        int buyout_price "任意"
        string shipping_payer
        string shipping_method
    }
    Auction {
        int id PK
        int listing_id FK,UK
        int highest_bidder_id FK "入札なしはnull"
        string status
        int current_price
        int bid_count
        boolean auto_extension
        datetime ends_at
        string end_reason
    }
    Bid {
        int id PK "受付順"
        int auction_id FK
        int bidder_id FK
        int max_amount "本人以外へ非公開"
        datetime accepted_at
    }
    BidRequest {
        int id PK
        int auction_id FK
        int user_id FK
        string idempotency_key
        string request_hash
        int status_code
        string response_body
        int bid_id FK "拒否時はnull"
    }
    Order {
        int id PK
        int auction_id FK,UK
        int listing_id FK
        int buyer_id FK
        int seller_id FK
        int amount
        string status
        string title "取引時点の写し"
        string description "取引時点の写し"
        string condition "取引時点の写し"
        string shipping_payer "取引時点の写し"
        string shipping_method "取引時点の写し"
    }
```

- `||` はちょうど1、`o|` は0または1、`o{` は0件以上を表す。例えば下書きのListingにはAuctionがなく、公開後は最大1件のAuctionが紐づく。
- `AuthIdentity` の `(provider, provider_subject)`、`BidRequest` の `(auction_id, user_id, idempotency_key)` は複合一意制約。メールやニックネームは会員を統合するキーではない。
- `OAuthAttempt` はログイン前の一時データで、Userへの外部キーは持たない。state・ブラウザ照合・nonceで認証開始とcallbackを結び付け、成功後にAuthIdentityとSessionへつなぐ。
- OrderはAuctionに最大1件。Listingへの線は別途持つ外部キーを示すもので、複数Orderを作る処理を示してはいない。落札者なしの終了ではOrderを作らない。
- 上表の画像・ウォッチ・決済・配送・通知・通報・監査等の将来エンティティは、この実装ER図に混在させない。

操作に伴う読書き・処理順序は[データフローとUML](data-flow-and-uml.md)を参照。
