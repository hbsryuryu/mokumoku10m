"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { useMe } from "@/components/MeProvider";
import { ApiError, apiFetch } from "@/lib/api-client";
import type { Me } from "@/lib/types";

const messages = {
  title: "プロフィール設定",
  lead: "出品者名などに表示する公開ニックネームを変更できます。",
  privacy: "Googleの氏名・メールアドレス・写真はここには表示されません。ニックネームを変更しても、Googleアカウントとの連携や出品・入札の紐づけは変わりません。",
  loading: "プロフィールを読み込み中…",
  guest: "プロフィールを設定するには、ログインしてください。",
  loadError: "プロフィールを取得できませんでした。接続を確認して、もう一度お試しください。",
  lengthError: "公開ニックネームは前後の空白を除いて1〜30文字で入力してください。",
  saveError: "保存を確認できませんでした。入力内容を残しています。再試行するか、ページを再読み込みして保存状態を確認してください。",
  saved: "公開ニックネームを保存しました。",
};

/** 本人の公開名を取得・編集し、未認証・取得失敗・保存結果を区別して案内する。 */
export default function ProfileSettingsPage() {
  const { refresh } = useMe();
  const [status, setStatus] = useState<"loading" | "ready" | "guest" | "error">("loading");
  const [member, setMember] = useState<Me | null>(null);
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);

  const loadProfile = useCallback(/* セッションから本人を取得し、通信失敗をゲストと誤認せず再試行可能にする。 */ async () => {
    setStatus("loading");
    try {
      const current = await apiFetch<Me>("/me");
      setMember(current);
      setName(current.displayName ?? "");
      setStatus("ready");
    } catch (cause) {
      setStatus(cause instanceof ApiError && cause.status === 401 ? "guest" : "error");
    }
  }, []);

  useEffect(/* 初回表示で編集対象の本人情報をサーバーから取得する。 */ () => {
    void loadProfile();
  }, [loadProfile]);

  const normalized = name.trim();
  const length = Array.from(normalized).length;
  const valid = length >= 1 && length <= 30;
  const changed = normalized !== (member?.displayName ?? "");

  /** 入力を検証して本人の公開名だけを保存し、成功後に共通の会員表示も更新する。 */
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!member || !valid || !changed || savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setNotice(null);
    setError(null);
    setFieldError(null);
    try {
      const updated = await apiFetch<Me>("/me", {
        method: "PATCH",
        body: JSON.stringify({ displayName: normalized }),
      });
      setMember(updated);
      setName(updated.displayName ?? "");
      setNotice(messages.saved);
      // 更新APIの成功を基準に保存を案内し、ヘッダーはサーバーから本人情報を再取得する。
      await refresh();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) {
        setMember(null);
        setName("");
        setStatus("guest");
        await refresh();
      } else if (cause instanceof ApiError && cause.status === 422) {
        setFieldError(messages.lengthError);
      } else {
        setError(messages.saveError);
      }
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  /** 未保存の編集と通知を破棄し、最後に取得または保存した公開名へ戻す。 */
  function reset() {
    setName(member?.displayName ?? "");
    setNotice(null);
    setError(null);
    setFieldError(null);
  }

  const inputError = !valid && name !== (member?.displayName ?? "") ? messages.lengthError : fieldError;

  return (
    <main className="page">
      <h1>{messages.title}</h1>
      <p className="page-lead">{messages.lead}</p>
      {status === "loading" && <p role="status">{messages.loading}</p>}
      {status === "guest" && (
        <p className="notice notice-info">
          {messages.guest} <Link href="/login?next=/me/profile">ログインへ</Link>
        </p>
      )}
      {status === "error" && (
        <div>
          <p className="notice notice-error" role="alert">{messages.loadError}</p>
          <button className="secondary-button" type="button" onClick={loadProfile}>再読み込み</button>
        </div>
      )}
      {status === "ready" && member && (
        <section className="panel" aria-label="公開プロフィール">
          <p className="notice notice-info">{messages.privacy}</p>
          <form className="form-grid" onSubmit={save} aria-busy={saving}>
            <label htmlFor="profile-name">公開ニックネーム</label>
            <input
              id="profile-name"
              className="form-input"
              value={name}
              required
              disabled={saving}
              aria-describedby={`profile-name-hint${inputError ? " profile-name-error" : ""}`}
              aria-invalid={!!inputError}
              onChange={/* 入力と編集状態を更新し、前の保存結果・エラーを消す。 */ (event) => {
                setName(event.target.value);
                setNotice(null);
                setError(null);
                setFieldError(null);
              }}
            />
            <p id="profile-name-hint" className="field-hint">前後の空白を除いて1〜30文字。本名や連絡先を含めないでください。（{length}/30文字）</p>
            {inputError && <p id="profile-name-error" className="field-error" role="alert">{inputError}</p>}
            {error && <p className="notice notice-error" role="alert">{error}</p>}
            {notice && <p className="notice notice-success" role="status">{notice}</p>}
            <div className="button-row">
              <button className="primary-link" type="submit" disabled={saving || !valid || !changed}>
                {saving ? "保存中…" : "変更を保存"}
              </button>
              <button className="secondary-button" type="button" onClick={reset} disabled={saving || name === (member.displayName ?? "")}>
                変更を取り消す
              </button>
            </div>
          </form>
        </section>
      )}
      <p className="button-row"><Link className="text-link" href="/me">マイページへ戻る</Link></p>
    </main>
  );
}
