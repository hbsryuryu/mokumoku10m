"use client";

// ログイン中の会員を画面全体で共有する。状態の正は FastAPI のセッション（GET /api/v1/me）。
// Next.js 側では独自のログイン状態やトークンを持たない（ADR-0005・ADR-0010）。

import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { ApiError, apiFetch } from "@/lib/api-client";
import type { Me } from "@/lib/types";

type MeState = { me: Me | null; loading: boolean; refresh: () => Promise<void> };

const MeContext = createContext<MeState>({ me: null, loading: true, refresh: /* Provider外で参照された場合の既定値として、会員情報を変更しない更新処理を用意する。 */ async () => {} });

/** サーバーで確認した本人情報と読込状態を全画面へ共有する。 */
export function MeProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(/* 本人情報をAPIから再取得し、未認証ならゲスト状態へ更新する。 */ async () => {
    try {
      setMe(await apiFetch<Me>("/me"));
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) console.error(error);
      setMe(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(/* 初回表示と更新処理の変更時に本人情報を読み込む。 */ () => {
    void refresh();
  }, [refresh]);

  return <MeContext.Provider value={{ me, loading, refresh }}>{children}</MeContext.Provider>;
}

/** 各画面から会員状態と再取得処理を参照できるようにする。 */
export function useMe(): MeState {
  return useContext(MeContext);
}
