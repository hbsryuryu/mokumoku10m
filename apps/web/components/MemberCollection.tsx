"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { useMe } from "@/components/MeProvider";
import { ListingCard } from "@/components/ListingCard";
import { ApiError, apiFetch } from "@/lib/api-client";
import { formatYen } from "@/lib/format";
import type { ListingPage, MyBidPage } from "@/lib/types";

/** 会員本人のウォッチまたは入札中一覧を、認証・空状態・エラー・ページ送り付きで表示する。 */
export function MemberCollection({ kind }: { kind: "watchlist" | "bids" }) {
  const { me, loading } = useMe();
  const [data, setData] = useState<MyBidPage | null>(null);
  const [filter, setFilter] = useState("all");
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [removing, setRemoving] = useState<number | null>(null);
  const title = kind === "watchlist" ? "ウォッチリスト" : "入札中の商品";
  const path = `/me/${kind}`;

  useEffect(/* 絞り込み・会員・ページが変わるたび取得し、古い要求の結果を無視する。 */ () => {
    let cancelled = false;
    setData(null); setError(null); setExpired(false);
    if (!me) return;
    const query = `?limit=20&offset=${offset}${kind === "watchlist" ? `&status=${filter}` : ""}`;
    apiFetch<ListingPage | MyBidPage>(path + query).then(/* ウォッチも入札一覧と共通のカード表示へ変換する。 */ result => {
      if (cancelled) return;
      setData(kind === "watchlist" ? { ...result, items: (result as ListingPage).items.map(
        /* ウォッチでは本人の入札額・競争状態を表示しない。 */ listing => ({ listing, myMaxAmountYen: 0, isLeading: false }),
      ) } : result as MyBidPage);
    }).catch(/* セッション失効を通信エラーと区別し、未取得の一覧を空として表示しない。 */ cause => {
      if (cancelled) return;
      if (cause instanceof ApiError && cause.status === 401) setExpired(true);
      else setError("一覧を取得できませんでした。再読み込みしてください。");
    });
    return /* 絞り込み前の応答が新しい一覧を上書きしないようにする。 */ () => { cancelled = true; };
  }, [me, kind, path, offset, filter, attempt]);

  /** 本人のウォッチだけを解除し、最後の1件なら前ページへ戻って一覧を更新する。 */
  async function remove(id: number) {
    if (removing !== null) return;
    setRemoving(id); setError(null);
    try {
      await apiFetch(`/me/watchlist/${id}`, { method: "DELETE" });
      if (data?.items.length === 1 && offset > 0) setOffset(offset - 20);
      else setAttempt(attempt + 1);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) setExpired(true);
      else setError("解除を確認できませんでした。再読み込みしてください。");
    } finally { setRemoving(null); }
  }

  if (loading) return <main className="page"><p role="status">会員情報を確認中…</p></main>;
  if (!me || expired) return <main className="page"><h1>{title}</h1><p className="notice notice-info">ログインしてください。 <Link href={`/login?next=${path}`}>ログインへ</Link></p></main>;
  return <main className="page">
    <h1>{title}</h1>
    <p className="page-lead">{kind === "watchlist" ? "気になる商品を確認できます。終了通知はまだ送信されません。" : "開催中の商品だけを表示します。締切の判定と入札可否はサーバーが確認します。"}</p>
    <p><Link className="text-link" href="/me">マイページへ戻る</Link></p>
    {kind === "watchlist" && <label>表示する商品 <select aria-label="表示する商品" className="form-input" value={filter}
      onChange={/* 絞り込み変更時は先頭ページへ戻る。 */ event => { setFilter(event.target.value); setOffset(0); }}>
      <option value="all">すべて</option><option value="active">開催中</option><option value="ended">終了分</option>
    </select></label>}
    {error && <p className="notice notice-error" role="alert">{error}</p>}
    <button className="secondary-button" type="button" onClick={/* 最新の価格・終了状態や解除結果を再取得する。 */ () => setAttempt(attempt + 1)}>再読み込み</button>
    {!data && !error && <p role="status">読み込み中…</p>}
    {data?.items.length === 0 && <p className="notice notice-info">該当する商品はありません。</p>}
    <div className="listing-grid" style={{ marginTop: 20 }}>
      {data?.items.map(/* 商品への導線と本人だけの入札状態、またはウォッチ解除を表示する。 */ item => <div key={item.listing.id}>
        <ListingCard item={item.listing} />
        {kind === "bids" ? <p className={`notice ${item.isLeading ? "notice-success" : "notice-warn"}`}>
          {item.isLeading ? "最高額入札中" : "高値更新されています"}<br />自分の最高入札額：{formatYen(item.myMaxAmountYen)}
        </p> : <button className="secondary-button" type="button" disabled={removing !== null}
          onClick={/* 選択した商品を本人のウォッチから解除する。 */ () => void remove(item.listing.id)}>ウォッチを解除</button>}
      </div>)}
    </div>
    <div className="button-row">
      <button className="secondary-button" type="button" disabled={offset === 0 || !data} onClick={/* 直前の一覧ページを取得する。 */ () => setOffset(offset - 20)}>前へ</button>
      <button className="secondary-button" type="button" disabled={!data?.hasMore} onClick={/* 続きの一覧ページを取得する。 */ () => setOffset(offset + 20)}>次へ</button>
    </div>
  </main>;
}
