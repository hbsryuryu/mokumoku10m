"use client";

// 出品（LST-004）。下書きを作り、そのまま公開するか、下書きとして保存する。
// 入力の上限は ADR-0008 の仮の値（API と同じ）。最終的な確認は API が行う。

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { useMe } from "@/components/MeProvider";
import { ApiError, apiFetch, apiPost, fieldErrors } from "@/lib/api-client";
import type { Category, Listing } from "@/lib/types";

const CONDITIONS = [
  ["new", "新品・未使用"],
  ["like_new", "目立った傷や汚れなし"],
  ["some_wear", "やや傷や汚れあり"],
  ["worn", "傷や汚れあり"],
] as const;
const DURATIONS = [
  [24, "1日"],
  [72, "3日"],
  [168, "7日"],
] as const;

export default function SellPage() {
  const { me, loading } = useMe();
  const router = useRouter();
  const [categories, setCategories] = useState<Category[]>([]);
  const [form, setForm] = useState({
    title: "",
    description: "",
    categoryId: "",
    condition: "like_new",
    shippingPayer: "seller",
    shippingMethod: "",
    startPriceYen: "1000",
    buyoutPriceYen: "",
    autoExtension: true,
    durationHours: "72",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [draftId, setDraftId] = useState<number | null>(null);
  const submitting = useRef(false);

  useEffect(() => {
    apiFetch<Category[]>("/categories")
      .then((list) => {
        setCategories(list);
        setForm((f) => ({ ...f, categoryId: f.categoryId || String(list[0]?.id ?? "") }));
      })
      .catch(() => setMessage("カテゴリを読み込めませんでした"));
  }, []);

  if (loading) return <main className="page">読み込み中…</main>;
  if (!me) {
    return (
      <main className="page">
        <h1>出品する</h1>
        <p className="notice notice-info">
          出品するにはログインしてください。 <Link href="/login?next=/sell">ログインへ</Link>
        </p>
      </main>
    );
  }

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function submit(publish: boolean) {
    if (submitting.current || draftId !== null) return;
    if (files.length > 10 || files.some(/* 受信前にも枚数とサイズを確認して無駄な送信を避ける。 */ file => file.size > 5 * 1024 * 1024)) {
      setMessage("画像は10枚まで、1枚5MiB以内で選んでください。"); return;
    }
    submitting.current = true;
    setBusy(true);
    setErrors({});
    setMessage(null);
    try {
      const draft = await apiPost<Listing>("/listings", {
        title: form.title,
        description: form.description,
        categoryId: Number(form.categoryId),
        condition: form.condition,
        shippingPayer: form.shippingPayer,
        shippingMethod: form.shippingMethod,
        startPriceYen: Number(form.startPriceYen),
        buyoutPriceYen: form.buyoutPriceYen ? Number(form.buyoutPriceYen) : null,
        autoExtension: form.autoExtension,
        durationHours: Number(form.durationHours),
      });
      setDraftId(draft.id);
      let version = draft.version;
      for (const file of files) {
        const uploaded = await apiFetch<{ version: number }>(`/listings/${draft.id}/images?expectedVersion=${version}`, {
          method: "POST", body: file, headers: { "Content-Type": file.type },
        });
        version = uploaded.version;
      }
      if (publish) {
        await apiPost(`/listings/${draft.id}/publish`, { expectedVersion: version });
      }
      router.push(`/listings/${draft.id}`);
    } catch (error) {
      setErrors(fieldErrors(error));
      setMessage(error instanceof ApiError ? error.message : "保存できませんでした");
      submitting.current = false;
      setBusy(false);
    }
  }

  const err = (field: string) => errors[field] && <p className="field-error">{errors[field]}</p>;

  return (
    <main className="page">
      <h1>出品する</h1>
      <p className="page-lead">次に大切にしてくれる人へ、届けましょう。</p>
      <form
        className="panel form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          void submit(true);
        }}
      >
        <label htmlFor="title">商品名 <small>60文字まで</small></label>
        <input id="title" className="form-input" maxLength={60} required value={form.title} onChange={set("title")} placeholder="例：木の持ち手の小さなかご" />
        {err("title")}

        <label htmlFor="description">商品の説明 <small>500文字まで</small></label>
        <textarea id="description" className="form-input" maxLength={500} rows={4} required value={form.description} onChange={set("description")} />
        {err("description")}

        <label htmlFor="category">カテゴリ</label>
        <select id="category" className="form-input" value={form.categoryId} onChange={set("categoryId")}>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        {err("categoryId")}

        <label htmlFor="condition">商品の状態</label>
        <select id="condition" className="form-input" value={form.condition} onChange={set("condition")}>
          {CONDITIONS.map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>

        <label htmlFor="shippingPayer">送料の負担</label>
        <select id="shippingPayer" className="form-input" value={form.shippingPayer} onChange={set("shippingPayer")}>
          <option value="seller">出品者が負担</option>
          <option value="buyer">落札者が負担</option>
        </select>

        <label htmlFor="shippingMethod">配送方法 <small>80文字まで</small></label>
        <input id="shippingMethod" className="form-input" maxLength={80} required value={form.shippingMethod} onChange={set("shippingMethod")} placeholder="例：ゆうパケット" />
        {err("shippingMethod")}

        <label htmlFor="startPrice">開始価格（円） <small>1〜10,000,000</small></label>
        <input id="startPrice" className="form-input" type="number" min={1} max={10_000_000} step={1} required value={form.startPriceYen} onChange={set("startPriceYen")} />
        {err("startPriceYen")}

        <label htmlFor="buyoutPrice">即決価格（円） <small>任意。開始価格より高い金額</small></label>
        <input id="buyoutPrice" className="form-input" type="number" min={1} max={10_000_000} step={1} value={form.buyoutPriceYen} onChange={set("buyoutPriceYen")} />
        {err("buyoutPriceYen")}

        <label htmlFor="duration">開催期間</label>
        <select id="duration" className="form-input" value={form.durationHours} onChange={set("durationHours")}>
          {DURATIONS.map(([hours, label]) => (
            <option key={hours} value={hours}>{label}</option>
          ))}
        </select>

        <label className="check-row">
          <input type="checkbox" checked={form.autoExtension} onChange={(e) => setForm((f) => ({ ...f, autoExtension: e.target.checked }))} />
          自動延長あり（終了5分前以降に価格が上がると5分延長）
        </label>

        {message && <p className="notice notice-error" role="alert">{message}</p>}
        <label htmlFor="listing-images">商品画像（任意・10枚まで）</label>
        <input id="listing-images" type="file" multiple accept="image/jpeg,image/png,image/webp" disabled={busy || draftId !== null}
          onChange={/* 選択順を保持して下書き作成後に画像を追加する。 */ event => setFiles(Array.from(event.target.files ?? []))} />
        <p className="field-hint">JPEG・PNG・WebP、1枚5MiB以内。保存時に位置情報等を除去します。公開するとすぐにオークションが始まります。</p>
        {draftId !== null && <p className="notice notice-info"><Link href={`/listings/${draftId}`}>作成済みの下書き・画像を確認する</Link>。画像の保存や公開に失敗した場合は、ここから続けてください。</p>}
        <div className="button-row">
          <button className="primary-link" type="submit" disabled={busy || draftId !== null}>
            出品する（公開） <span>↗</span>
          </button>
          <button className="secondary-button" type="button" disabled={busy || draftId !== null} onClick={() => void submit(false)}>
            下書きとして保存
          </button>
        </div>
      </form>
    </main>
  );
}
