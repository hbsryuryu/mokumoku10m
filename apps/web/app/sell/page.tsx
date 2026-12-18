"use client";

// 出品（LST-004）。下書きを作り、そのまま公開するか、下書きとして保存する。
// 入力の上限は ADR-0008 の仮の値（API と同じ）。最終的な確認は API が行う。

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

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

/** ログイン済み会員の出品入力・下書き保存・公開を提供し、入力エラーを項目ごとに表示する。 */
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

  useEffect(/* 出品入力に使うカテゴリを初回表示で取得する。 */ () => {
    apiFetch<Category[]>("/categories")
      .then(/* カテゴリ一覧を反映し、未選択なら初期カテゴリを設定する。 */ (list) => {
        setCategories(list);
        setForm(/* 他の入力値を維持したまま、未設定のカテゴリだけを補う。 */ (f) => ({ ...f, categoryId: f.categoryId || String(list[0]?.id ?? "") }));
      })
      .catch(/* カテゴリの取得失敗を表示して入力できない理由を案内する。 */ () => setMessage("カテゴリを読み込めませんでした"));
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

  const set = /* 指定された入力項目だけを更新するイベントハンドラを作る。 */ (key: keyof typeof form) => /* 入力イベントから項目の新しい値を取り出してフォーム状態へ渡す。 */ (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm(/* 他の入力値を維持して、対象項目の値だけを更新する。 */ (f) => ({ ...f, [key]: e.target.value }));

  /** 下書きを作成し、指定時は公開して詳細へ移動する。APIの入力エラーはフォームへ戻す。 */
  async function submit(publish: boolean) {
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
      if (publish) {
        await apiPost(`/listings/${draft.id}/publish`, { expectedVersion: draft.version });
      }
      router.push(`/listings/${draft.id}`);
    } catch (error) {
      setErrors(fieldErrors(error));
      setMessage(error instanceof ApiError ? error.message : "保存できませんでした");
      setBusy(false);
    }
  }

  const err = /* 指定入力欄に対応するエラーメッセージがある場合だけ表示する。 */ (field: string) => errors[field] && <p className="field-error">{errors[field]}</p>;

  return (
    <main className="page">
      <h1>出品する</h1>
      <p className="page-lead">次に大切にしてくれる人へ、届けましょう。</p>
      <form
        className="panel form-grid"
        onSubmit={/* 通常のフォーム遷移を止め、公開を伴う保存処理を開始する。 */ (e) => {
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
          {categories.map(/* 取得したカテゴリを選択肢として表示する。 */ (c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        {err("categoryId")}

        <label htmlFor="condition">商品の状態</label>
        <select id="condition" className="form-input" value={form.condition} onChange={set("condition")}>
          {CONDITIONS.map(/* 商品の状態コードと日本語ラベルを選択肢として表示する。 */ ([value, label]) => (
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
          {DURATIONS.map(/* 開催期間を時間数と日本語ラベルの選択肢として表示する。 */ ([hours, label]) => (
            <option key={hours} value={hours}>{label}</option>
          ))}
        </select>

        <label className="check-row">
          <input type="checkbox" checked={form.autoExtension} onChange={/* 自動延長チェックの変更を出品フォームへ反映する。 */ (e) => setForm(/* 他の入力値を維持したまま自動延長の有効・無効だけを更新する。 */ (f) => ({ ...f, autoExtension: e.target.checked }))} />
          自動延長あり（終了5分前以降に価格が上がると5分延長）
        </label>

        {message && <p className="notice notice-error" role="alert">{message}</p>}
        <p className="notice notice-warn">画像の登録はまだできません（準備中）。公開するとすぐにオークションが始まります。</p>
        <div className="button-row">
          <button className="primary-link" type="submit" disabled={busy}>
            出品する（公開） <span>↗</span>
          </button>
          <button className="secondary-button" type="button" disabled={busy} onClick={/* 公開せず下書きとして保存する処理を開始する。 */ () => void submit(false)}>
            下書きとして保存
          </button>
        </div>
      </form>
    </main>
  );
}
