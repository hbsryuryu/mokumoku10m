"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { useMe } from "@/components/MeProvider";
import { apiFetch } from "@/lib/api-client";

/** 本人の登録状態を確認し、公開出品のウォッチ登録・解除を冪等APIで切り替える。 */
export function WatchButton({ listingId }: { listingId: number }) {
  const { me, loading } = useMe();
  const [watched, setWatched] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(/* 会員や商品の変更時に登録状態を読み直し、古い応答を表示しない。 */ () => {
    let cancelled = false;
    setWatched(null); setError(null);
    if (!me) return;
    apiFetch<{ watched: boolean }>(`/me/watchlist/${listingId}`)
      .then(/* 本人の登録有無を初期表示する。 */ result => { if (!cancelled) setWatched(result.watched); })
      .catch(/* 状態取得の失敗を登録なしと誤認せず、再試行を提示する。 */ () => { if (!cancelled) setError("ウォッチの状態を取得できませんでした。"); });
    return /* 別の会員・商品へ移った後の応答を無視する。 */ () => { cancelled = true; };
  }, [me, listingId, attempt]);

  /** 登録状態が判明している場合だけ更新し、成功した時点で画面へ反映する。 */
  async function toggle() {
    if (watched === null || busy) return;
    setBusy(true); setError(null);
    try {
      await apiFetch(`/me/watchlist/${listingId}`, { method: watched ? "DELETE" : "PUT" });
      setWatched(!watched);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "ウォッチを変更できませんでした。"); }
    finally { setBusy(false); }
  }

  if (loading) return <p role="status">会員情報を確認中…</p>;
  if (!me) return <p><Link className="text-link" href={`/login?next=/listings/${listingId}`}>ログインしてウォッチする</Link></p>;
  return <div className="watch-controls">
    <button className="secondary-button" type="button" disabled={busy || watched === null} aria-pressed={watched ?? false} onClick={toggle}>
      {busy ? "更新中…" : watched === null ? "確認中…" : watched ? "ウォッチを解除" : "ウォッチに登録"}
    </button>
    {error && <><p className="notice notice-error" role="alert">{error}</p>
      <button className="secondary-button" type="button" disabled={busy} onClick={/* 登録結果が不明な場合にサーバーの状態を再確認する。 */ () => setAttempt(attempt + 1)}>状態を再確認</button></>}
  </div>;
}
