import Link from "next/link";

/** 閲覧できない出品や存在しないページに対し、一覧へ戻れる404画面を表示する。 */
export default function NotFound() {
  return (
    <main className="page">
      <h1>ページが見つかりません</h1>
      <p className="page-lead">出品が終了・取り下げされたか、URL が間違っている可能性があります。</p>
      <Link className="text-link" href="/">
        トップへ戻る
      </Link>
    </main>
  );
}
