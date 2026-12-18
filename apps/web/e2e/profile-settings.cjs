// NODE_PATH=<temporary Playwright install>/node_modules node apps/web/e2e/profile-settings.cjs
// API応答を模擬し、実会員の公開名や開発DBを変更しない。
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(/* プロフィールの表示・保存・再試行・セッション失効・モバイル操作を模擬APIで検証する。 */ async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const base = process.env.WEB_URL || 'http://localhost:3000';
  const context = await browser.newContext();
  const page = await context.newPage();
  let member = { id: 42, displayName: '変更前', role: 'member' };
  let mode = 'normal';
  let patchCount = 0;
  let releaseSave;
  let signalSave;
  const saveStarted = new Promise(/* 保存要求の到着を通知し、固定時間の待機に依存せず二重送信を検証する。 */ resolve => { signalSave = resolve; });
  const errors = [];
  page.on('pageerror', /* 画面の未処理例外を収集し、操作が成功してもJS異常がないか確認する。 */ error => errors.push(error.message));
  await context.route('**/api/v1/**', /* 会員情報と更新結果を制御し、成功・通信失敗・入力不正・期限切れを再現する。 */ async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/v1/me') {
      if (mode === 'guest') return route.fulfill({ status: 401, json: { error: { code: 'UNAUTHENTICATED' } } });
      if (route.request().method() === 'PATCH') {
        patchCount++;
        if (mode === 'save-failure') return route.abort();
        if (mode === 'validation') return route.fulfill({ status: 422, json: { error: { code: 'VALIDATION_ERROR' } } });
        if (mode === 'expired') {
          mode = 'guest';
          return route.fulfill({ status: 401, json: { error: { code: 'UNAUTHENTICATED' } } });
        }
        if (mode === 'slow') await new Promise(/* 保存応答を保留し、入力無効化と二重送信防止を検証できるようにする。 */ resolve => { releaseSave = resolve; signalSave(); });
        member = { ...member, displayName: route.request().postDataJSON().displayName };
      } else if (mode === 'load-failure') return route.abort();
      return route.fulfill({ json: member });
    }
    if (path === '/api/v1/me/listings') return route.fulfill({ json: { items: [], hasMore: false, limit: 50, offset: 0 } });
    if (path === '/api/v1/me/orders') return route.fulfill({ json: [] });
    return route.fulfill({ json: { googleEnabled: true, devLoginEnabled: false } });
  });
  try {
    await page.goto(`${base}/me`);
    await page.getByRole('link', { name: 'プロフィール設定', exact: true }).click();
    const input = page.getByLabel('公開ニックネーム', { exact: true });
    await input.waitFor();
    assert.equal(await input.inputValue(), '変更前');
    const save = page.getByRole('button', { name: '変更を保存', exact: true });
    assert.equal(await save.isDisabled(), true);
    await input.fill('   ');
    assert.equal(await save.isDisabled(), true);
    await input.fill('あ'.repeat(31));
    assert.equal(await save.isDisabled(), true);
    await page.locator('#profile-name-error').waitFor();
    await input.fill('あ'.repeat(30));
    assert.equal(await save.isEnabled(), true);
    await input.fill('😀'.repeat(30));
    assert.equal(await save.isEnabled(), true);
    await input.fill('一時編集');
    await page.getByRole('button', { name: '変更を取り消す' }).click();
    assert.equal(await input.inputValue(), '変更前');
    assert.equal(patchCount, 0);

    mode = 'slow';
    await input.fill('  新しい名前  ');
    await input.press('Enter');
    await page.getByRole('button', { name: '保存中…' }).waitFor();
    assert.equal(await input.isDisabled(), true);
    await page.waitForFunction(/* 保存中のフォームがアクセシビリティ上も処理中であることを確認する。 */ () => document.querySelector('form[aria-busy="true"]') !== null);
    await page.locator('form[aria-busy]').evaluate(/* 保存中に再度submitされても追加要求を送らないことを確認する。 */ form => form.requestSubmit());
    await saveStarted;
    assert.equal(patchCount, 1);
    assert.equal(typeof releaseSave, 'function');
    mode = 'normal';
    releaseSave();
    await page.getByRole('status').filter({ hasText: '公開ニックネームを保存しました。' }).waitFor();
    assert.equal(patchCount, 1);
    assert.equal(await input.inputValue(), '新しい名前');
    await page.getByText('新しい名前 さん', { exact: true }).waitFor();
    await page.reload();
    await input.waitFor();
    assert.equal(await input.inputValue(), '新しい名前');
    await page.getByRole('link', { name: 'マイページへ戻る' }).click();
    await page.getByText('新しい名前 さんの出品と取引', { exact: true }).waitFor();
    await page.getByRole('link', { name: 'プロフィール設定', exact: true }).click();

    mode = 'save-failure';
    await input.fill('再試行する名前');
    await save.click();
    await page.getByText(/保存を確認できませんでした/).waitFor();
    assert.equal(await input.inputValue(), '再試行する名前');
    mode = 'validation';
    await save.click();
    await page.locator('#profile-name-error').waitFor();
    assert.equal(await input.getAttribute('aria-invalid'), 'true');
    mode = 'normal';
    await save.click();
    await page.getByText('公開ニックネームを保存しました。', { exact: true }).waitFor();

    mode = 'load-failure';
    await page.reload();
    await page.getByText(/プロフィールを取得できませんでした/).waitFor();
    mode = 'normal';
    await page.getByRole('button', { name: '再読み込み' }).click();
    await input.waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(/* モバイル幅でページ全体が横にはみ出していないか検証する。 */ () => document.documentElement.scrollWidth <= window.innerWidth));
    mode = 'expired';
    await input.fill('期限切れ確認');
    await save.click();
    const login = page.getByRole('link', { name: 'ログインへ', exact: true });
    await login.waitFor();
    assert.equal(await login.getAttribute('href'), '/login?next=/me/profile');
    assert.equal(await input.count(), 0);
    await page.reload();
    await login.waitFor();
    assert.equal(await input.count(), 0);
    assert.deepEqual(errors, []);
    console.log('PASS: profile navigation, validation, save, header/mypage/reload, reset, duplicate prevention, errors/retry, session expiry, mobile. API mocked; real accounts unchanged.');
  } finally {
    await browser.close();
  }
})().catch(/* 検証失敗を表示し、CIや呼出元へ非ゼロ終了コードを返す。 */ error => { console.error(error); process.exitCode = 1; });
