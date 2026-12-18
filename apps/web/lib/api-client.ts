"use client";

// ブラウザから API を呼ぶ。/api/* は Next.js が FastAPI に転送するので、同じオリジンの相対 URL で呼ぶ（ADR-0010）。
// ログインの Cookie は HttpOnly なので JavaScript からは触らず、ブラウザが自動で送る。

import type { ApiErrorBody } from "./types";

export class ApiError extends Error {
  /** HTTP状態・業務エラーコード・フィールド詳細を保持し、画面が失敗理由を扱えるようにする。 */
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

/** 同一OriginのAPIへCookie付きで要求し、共通エラーを例外へ変換してJSONを返す。 */
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "通信できませんでした。接続を確認して、もう一度お試しください");
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(/* JSONでない応答は本文なしとして扱い、HTTP状態に基づくエラー処理を続ける。 */ () => null);
  if (!response.ok) {
    const error = (body as ApiErrorBody | null)?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "HTTP_ERROR",
      error?.message ?? `エラーが発生しました（${response.status}）`,
      error?.details ?? {},
    );
  }
  return body as T;
}

/** JSON本文付きのPOST要求を組み立て、冪等性ヘッダーなどを共通通信処理へ渡す。 */
export function apiPost<T>(path: string, body: unknown, headers: Record<string, string> = {}): Promise<T> {
  return apiFetch<T>(path, { method: "POST", body: JSON.stringify(body), headers });
}

/** 入力エラー（VALIDATION_ERROR）の項目ごとのメッセージを取り出す。 */
export function fieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || error.code !== "VALIDATION_ERROR") return {};
  const fields = (error.details.fields as { field: string; message: string }[] | undefined) ?? [];
  return Object.fromEntries(fields.map(/* フィールド名とエラーメッセージの組を作り、入力欄への対応付けに使う。 */ (f) => [f.field, f.message]));
}
