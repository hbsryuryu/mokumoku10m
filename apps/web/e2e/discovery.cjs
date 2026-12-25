// 一時DB・検証用Webを起動して実行する。通常の開発DBに対して実行しない。
// WEB_URL=http://localhost:13000 NODE_PATH=<Playwright>/node_modules node apps/web/e2e/discovery.cjs
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

const base = process.env.WEB_URL;
if (!base) throw new Error('一時DBに接続したWEB_URLを明示してください');
const run = Date.now().toString(36);
const errors = [];

/** 独立したCookieを持つテスト会員を画面からログインさせる。 */
async function login(browser, name) {
  const context = await browser.newContext();
  const page = await context.newPage();
  page.on('pageerror', /* ブラウザの未処理例外を収集する。 */ error => errors.push(error.message));
  await page.goto(`${base}/login`);
  await page.getByLabel('表示名', { exact: true }).fill(`${name}-${run}`);
  await page.getByRole('button', { name: /開発用ログイン/ }).click();
  await page.waitForURL(`${base}/`);
  return { context, page };
}

/** 最高入札額の入力・確認・確定を行い、APIの受付結果を検証する。 */
async function bid(page, amount) {
  await page.locator('#bid-amount').fill(String(amount));
  await page.getByRole('button', { name: /入札内容を確認する/ }).click();
  const response = page.waitForResponse(/* 確定ボタンの入札POSTだけを待機する。 */ response => response.request().method() === 'POST' && response.url().endsWith('/bids'));
  await page.getByRole('button', { name: /入札を確定する/ }).click();
  assert.equal((await response).status(), 201);
}

(/* 実APIとブラウザで画像・公開・ウォッチ・入札中一覧・エラー回復を一巡する。 */ async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const seller = await login(browser, 'seller');
    const a = await login(browser, 'buyer-a');
    const b = await login(browser, 'buyer-b');
    const guestContext = await browser.newContext();
    const guest = await guestContext.newPage();
    await seller.page.goto(`${base}/sell`);
    await seller.page.locator('#title').fill(`画像付きテスト-${run}`);
    await seller.page.locator('#description').fill('一時DBでのブラウザ検証');
    await seller.page.locator('#shippingMethod').fill('郵送');
    const png = await seller.page.evaluate(/* 外部画像を取得せず、テスト用の商品画像を生成する。 */ () => {
      const canvas = document.createElement('canvas'); canvas.width = 40; canvas.height = 30;
      const ctx = canvas.getContext('2d'); ctx.fillStyle = '#64976b'; ctx.fillRect(0, 0, 40, 30);
      return canvas.toDataURL('image/png').split(',')[1];
    });
    const file = { name: 'test.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') };
    await seller.page.locator('#listing-images').setInputFiles(file);
    await seller.page.getByRole('button', { name: '下書きとして保存' }).click();
    await seller.page.waitForURL(/\/listings\/\d+$/);
    const detail = seller.page.url();
    const id = detail.split('/').pop();
    await seller.page.waitForFunction(/* アップロードした画像が実際に取得・描画されることを確認する。 */ () => document.querySelector('img.listing-photo')?.naturalWidth > 0);
    let listing = await (await seller.context.request.get(`${base}/api/v1/listings/${id}`)).json();
    assert.equal(listing.images.length, 1);
    assert.equal((await guestContext.request.get(base + listing.images[0].url)).status(), 404);

    await seller.page.locator('#draft-image').setInputFiles(file);
    await seller.page.getByRole('button', { name: '画像2を表示', exact: true }).waitFor();
    await seller.page.getByRole('button', { name: '画像1を削除', exact: true }).click();
    await seller.page.getByRole('button', { name: '画像2を表示', exact: true }).waitFor({ state: 'detached' });
    listing = await (await seller.context.request.get(`${base}/api/v1/listings/${id}`)).json();
    assert.equal(listing.images.length, 1);
    seller.page.once('dialog', /* 公開開始の確認に同意する。 */ dialog => dialog.accept());
    await seller.page.getByRole('button', { name: /公開する/ }).click();
    await seller.page.getByText('あなたの出品です（自分の出品には入札できません）。', { exact: true }).waitFor();
    await seller.page.getByRole('button', { name: /早期終了/ }).waitFor();
    assert.equal((await guestContext.request.get(base + listing.images[0].url)).status(), 200);
    await guest.goto(detail);
    await guest.getByRole('link', { name: 'ログインしてウォッチする' }).waitFor();

    await a.page.goto(detail);
    await a.page.getByRole('button', { name: 'ウォッチに登録', exact: true }).click();
    await a.page.getByRole('button', { name: 'ウォッチを解除', exact: true }).waitFor();
    await a.page.goto(`${base}/me`);
    await a.page.getByRole('link', { name: 'ウォッチリスト', exact: true }).click();
    await a.page.getByRole('heading', { name: `画像付きテスト-${run}` }).waitFor();
    assert.equal((await b.context.request.get(`${base}/api/v1/me/watchlist`)).status(), 200);
    assert.equal((await (await b.context.request.get(`${base}/api/v1/me/watchlist`)).json()).items.length, 0);
    await a.page.getByLabel('表示する商品', { exact: true }).selectOption('ended');
    await a.page.getByText('該当する商品はありません。', { exact: true }).waitFor();
    await a.page.getByLabel('表示する商品', { exact: true }).selectOption('active');
    await a.page.getByRole('heading', { name: `画像付きテスト-${run}` }).waitFor();
    await a.page.getByRole('button', { name: 'ウォッチを解除', exact: true }).click();
    await a.page.getByText('該当する商品はありません。', { exact: true }).waitFor();

    await a.page.goto(detail);
    await bid(a.page, 1500);
    await a.page.goto(`${base}/me/bids`);
    await a.page.getByText('最高額入札中', { exact: false }).waitFor();
    await b.page.goto(detail);
    await bid(b.page, 2000);
    await a.page.reload();
    await a.page.getByText('高値更新されています', { exact: false }).waitFor();
    await a.page.getByText(/自分の最高入札額：¥1,500/).waitFor();
    assert.equal(await a.page.getByText(/自分の最高入札額：¥2,000/).count(), 0);

    await a.page.route('**/api/v1/me/bids?**', /* 通信を失敗させ、取得失敗を空一覧と誤認しないことを確認する。 */ route => route.abort());
    await a.page.getByRole('button', { name: '再読み込み', exact: true }).click();
    await a.page.getByText('一覧を取得できませんでした。再読み込みしてください。', { exact: true }).waitFor();
    await a.page.unroute('**/api/v1/me/bids?**');
    await a.page.getByRole('button', { name: '再読み込み', exact: true }).click();
    await a.page.getByText('高値更新されています', { exact: false }).waitFor();
    await a.page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await a.page.evaluate(/* モバイル幅で一覧が横にはみ出さないか確認する。 */ () => document.documentElement.scrollWidth <= window.innerWidth));
    if (process.env.DISCOVERY_SCREENSHOT) await a.page.screenshot({ path: process.env.DISCOVERY_SCREENSHOT, fullPage: true });
    await guest.goto(`${base}/me/bids`);
    await guest.getByRole('link', { name: 'ログインへ', exact: true }).waitFor();

    // 画像失敗時は下書きを残し、同じフォームから重複した出品を作らせない。
    await seller.page.goto(`${base}/sell`);
    await seller.page.locator('#title').fill(`不正画像テスト-${run}`);
    await seller.page.locator('#description').fill('公開せず下書きを保持する確認');
    await seller.page.locator('#shippingMethod').fill('郵送');
    await seller.page.locator('#listing-images').setInputFiles({ name: 'fake.png', mimeType: 'image/png', buffer: Buffer.from('not an image') });
    await seller.page.getByRole('button', { name: /出品する（公開）/ }).click();
    await seller.page.getByText(/JPEG・PNG・WebPの静止画像/).waitFor();
    assert.equal(await seller.page.getByRole('button', { name: '下書きとして保存' }).isDisabled(), true);
    await seller.page.getByRole('link', { name: '作成済みの下書き・画像を確認する', exact: true }).click();
    await seller.page.waitForURL(/\/listings\/\d+$/);
    const failedId = seller.page.url().split('/').pop();
    const failed = await (await seller.context.request.get(`${base}/api/v1/listings/${failedId}`)).json();
    assert.equal(failed.status, 'draft');
    assert.equal(failed.images.length, 0);
    assert.deepEqual(errors, []);
    console.log('PASS: real image upload/delete/publication, guest image permissions, watch isolation/filter/remove, own bids/high-price update, retry, mobile and login guidance.');
  } finally { await browser.close(); }
})().catch(/* 失敗を表示し、呼出元へ非ゼロの終了コードを返す。 */ error => { console.error(error); process.exitCode = 1; });
