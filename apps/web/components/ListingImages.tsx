"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { useMe } from "@/components/MeProvider";
import { apiFetch } from "@/lib/api-client";
import type { Listing } from "@/lib/types";

/** 商品画像を切り替えて表示し、本人の下書きだけに追加・削除操作を提供する。 */
export function ListingImages({ listing }: { listing: Listing }) {
  const router = useRouter();
  const { me } = useMe();
  const [selected, setSelected] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const images = listing.images ?? [];
  const current = images.find(/* 選択画像が削除された場合は先頭画像へ戻す。 */ image => image.id === selected) ?? images[0];
  const editable = me?.id === listing.seller.id && listing.status === "draft";

  /** 1枚を生バイナリで送り、版競合や通信失敗時は下書きの再読み込みを案内する。 */
  async function upload(event: React.ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (!file || busy) return;
    if (file.size > 5 * 1024 * 1024) { setMessage("画像は1枚5MiB以内にしてください"); input.value = ""; return; }
    setBusy(true); setMessage(null);
    try {
      await apiFetch(`/listings/${listing.id}/images?expectedVersion=${listing.version}`, {
        method: "POST", body: file, headers: { "Content-Type": file.type },
      });
      setMessage("画像を追加しました。");
      router.refresh();
    } catch (error) {
      setMessage(`${error instanceof Error ? error.message : "画像を保存できませんでした"}。再読み込みして保存状態を確認してください。`);
    } finally { setBusy(false); input.value = ""; }
  }

  /** 本人の下書き画像を版番号付きで削除し、表示と最新の版を再取得する。 */
  async function remove(id: number) {
    if (busy) return;
    setBusy(true); setMessage(null);
    try {
      await apiFetch(`/listings/${listing.id}/images/${id}?expectedVersion=${listing.version}`, { method: "DELETE" });
      setMessage("画像を削除しました。");
      router.refresh();
    } catch (error) { setMessage(error instanceof Error ? error.message : "削除できませんでした。再読み込みしてください。"); }
    finally { setBusy(false); }
  }

  return (
    <section aria-label="商品画像">
      <div className="product-image" style={{ maxHeight: 420 }}>
        {current ? <img className="listing-photo" src={current.url} alt={`${listing.title}の商品画像`} /> :
          <div className={`image-placeholder tone-${listing.id % 4}`} aria-label="画像なし">✦</div>}
      </div>
      <div className="image-thumbnails">
        {images.map(/* 追加順に画像選択ボタンと下書きの削除ボタンを表示する。 */ (image, index) => (
          <div key={image.id}>
            <button type="button" className="image-thumbnail" aria-label={`画像${index + 1}を表示`} aria-pressed={current?.id === image.id}
              onClick={/* 選んだ画像を大きい表示へ切り替える。 */ () => setSelected(image.id)}>
              <img src={image.url} alt="" />
            </button>
            {editable && <button className="text-button" type="button" disabled={busy} aria-label={`画像${index + 1}を削除`}
              onClick={/* 対象画像だけの削除を開始する。 */ () => void remove(image.id)}>削除</button>}
          </div>
        ))}
      </div>
      {editable && <div>
        <label htmlFor="draft-image">画像を追加（{images.length}/10枚）</label>
        <input id="draft-image" type="file" accept="image/jpeg,image/png,image/webp" disabled={busy || images.length >= 10} onChange={upload} />
        <p className="field-hint">JPEG・PNG・WebP、1枚5MiBまで。公開後は変更できません。</p>
      </div>}
      {message && <p className="notice notice-info" role="status">{message}</p>}
      {editable && <button className="secondary-button" type="button" disabled={busy} onClick={/* 競合・不明な保存状態を最新データから確認する。 */ () => router.refresh()}>画像を再読み込み</button>}
    </section>
  );
}
