"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { useMe } from "@/components/MeProvider";
import { apiFetch } from "@/lib/api-client";

/** 入力したキーワードから出品一覧へ移動できる検索フォームを表示する。 */
function SearchForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  return (
    <form
      className="search"
      role="search"
      onSubmit={/* 通常のフォーム送信を止め、空白除去済みキーワードを一覧URLへ反映する。 */ (event) => {
        event.preventDefault();
        const next = new URLSearchParams();
        if (q.trim()) next.set("q", q.trim());
        router.push(`/?${next.toString()}#listings`);
      }}
    >
      <label className="sr-only" htmlFor="search-input">
        商品を検索
      </label>
      <span aria-hidden="true">⌕</span>
      <input
        id="search-input"
        maxLength={100}
        placeholder="何をお探しですか？"
        autoComplete="off"
        value={q}
        onChange={/* 入力中のキーワードを検索フォームの状態に反映する。 */ (e) => setQ(e.target.value)}
      />
      <button aria-label="検索">検索</button>
    </form>
  );
}

/** 会員状態に応じたログイン・ログアウト・出品・検索の共通ナビゲーションを表示する。 */
export function SiteHeader() {
  const { me, loading, refresh } = useMe();
  const router = useRouter();

  /** ログアウト要求後に本人情報と画面を更新し、一覧へ戻す。 */
  async function logout() {
    await apiFetch("/auth/logout", { method: "POST" }).catch(/* ログアウト通信の失敗で画面処理を中断せず、続く本人情報取得で現在状態を確認する。 */ () => undefined);
    await refresh();
    router.push("/");
    router.refresh();
  }

  return (
    <header className="site-header">
      <Link className="brand" href="/" aria-label="めぐる市 ホーム">
        <span className="brand-mark">巡</span>
        <span>
          めぐる市<small>meguru ichi</small>
        </span>
      </Link>
      <Suspense fallback={<div className="search" />}>
        <SearchForm />
      </Suspense>
      <nav className="header-actions" aria-label="メインナビゲーション">
        {loading ? null : me ? (
          <>
            <span className="header-user">{me.displayName ?? "会員"} さん</span>
            <Link className="text-button" href="/me">
              マイページ
            </Link>
            <button className="text-button" type="button" onClick={logout}>
              ログアウト
            </button>
          </>
        ) : (
          <Link className="text-button" href="/login">
            ログイン
          </Link>
        )}
        <Link className="sell-button" href="/sell">
          <span>＋</span> 出品する
        </Link>
      </nav>
    </header>
  );
}
