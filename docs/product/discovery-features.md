# 商品画像・ウォッチ・入札中一覧

## 画面と利用者

- 出品フォームで画像を選択し、下書き作成後に順番に追加する。画像追加に失敗したら公開せず、作成済み下書きへのリンクから続行する。本文だけを再送して下書きを重複作成しない。
- 下書き詳細では本人が画像を追加・削除できる。商品一覧に先頭画像、詳細に画像切り替えを表示する。画像なしは既存の代替表示を維持する。
- 商品詳細でウォッチ登録・解除を操作できる。ゲストはログインへ案内する。マイページからウォッチ一覧 `/me/watchlist`、入札中一覧 `/me/bids` へ進める。
- ウォッチ一覧には全件・開催中・終了分、ページ送り、解除がある。入札中一覧には現在価格・自分の最高額・最高額入札中／高値更新、終了日時と商品詳細へのリンクを表示する。
- 読み込み・空状態・取得失敗と再試行・認証期限切れを区別する。操作中はボタンを無効化する。通知機能は今回含めない。

## API契約

接頭辞は `/api/v1`。更新と本人用一覧は有効なCookieセッションを必須とし、入力の会員IDを信用しない。

| API | 入出力・権限 |
|---|---|
| `POST /listings/{id}/images?expectedVersion=N` | 本人の下書きのみ。Content-Typeはimage/jpeg・image/png・image/webp、本文は画像バイナリ。201 `{image:{id,url,width,height},version}` |
| `GET /listings/{id}/images/{imageId}` | 出品の閲覧権限と同じ。JPEGバイナリ。private,no-store・nosniff |
| `DELETE /listings/{id}/images/{imageId}?expectedVersion=N` | 本人の下書きのみ。200 `{version}` |
| `GET /me/watchlist/{id}` | 本人の登録状態 `{watched:boolean}`。閲覧不可の出品は404 |
| `PUT /me/watchlist/{id}` | 公開出品を本人へ登録。再送も204 |
| `DELETE /me/watchlist/{id}` | 本人の登録だけを解除。不在・非公開化後も204 |
| `GET /me/watchlist?status=all&limit=20&offset=0` | statusはall・active・ended。ListingPage形式、登録が新しい順 |
| `GET /me/bids?limit=20&offset=0` | `{items:[{listing:ListingSummary,myMaxAmountYen,isLeading}],limit,offset,hasMore}`。本人が入札した開催中・締切前の出品を終了順で取得 |

本人用一覧は最大50件・offset最大10000。非公開出品は一覧に含めない。入札中の判定はサーバー時刻を使い、終了ジョブ実行前でも締切到来時点で除外する。

ListingOutに `images`、ListingSummaryに `thumbnailUrl` を追加する。金額は整数円、時刻はUTCで返して画面でJST表示する。最高額は本人のBidだけを集約し、他人には返さない。

画像上限・検査・保存方法は[ADR-0012](../adr/0012-discovery-mvp-provisional.md)による。画像の受信上限超過は413、未対応Content-Typeは415、実体不正は422、枚数・version・状態の競合は409。他人の画像変更・非公開画像の閲覧は404、未認証の更新は401。

## 受け入れ・検証計画

1. JPEG/PNG/WebPを実体で検証し、メタデータ除去・縮小・画像順・一覧先頭画像を確認する。
2. 偽装画像・SVG・アニメーション・サイズ／画素／枚数超過・古い版・他人／公開後の変更を拒否する。
3. 下書き画像は本人だけが取得でき、公開後はゲストが取得できる。下書き削除で画像も削除する。
4. ウォッチの重複登録・解除は冪等。会員間の分離・ページング・終了フィルター・非公開化を確認する。
5. 入札中は本人の最新最高額と集計値を表示し、同一出品を重複表示しない。別会員・締切後・停止・取り下げを除外する。
6. APIの統合・競合テスト、Web型チェック・ビルド、ブラウザで出品→画像→公開→ウォッチ→入札中確認を行う。既存の入札競合テストも実行する。

検証は一時DBとテスト会員で行い、実Googleアカウントのプロフィールを変更しない。実行結果はテスト記録へ残す。
