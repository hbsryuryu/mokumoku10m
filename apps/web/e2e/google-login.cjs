// NODE_PATH=<temporary Playwright install>/node_modules node apps/web/e2e/google-login.cjs
// Google画面への遷移は捕捉し、本人の認証・同意を自動操作しない。
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(/* Googleへの遷移を捕捉し、PKCE・Cookie・初回設定・キャンセル画面を検証する。実Googleの同意は操作しない。 */ async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const base = process.env.WEB_URL || 'http://localhost:3000';
  try {
    const context = await browser.newContext();
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', /* ログイン画面の未処理例外を集め、表示操作の異常を検出する。 */ error => errors.push(error.message));
    await page.route('https://accounts.google.com/**', /* Google画面への実アクセスを模擬ページに置き換え、認証情報を入力せず遷移先を検証する。 */ route => route.fulfill({
      contentType: 'text/html', body: '<title>Google redirect intercepted</title>',
    }));
    await page.goto(`${base}/login?next=/me`);
    await page.getByRole('link', { name: 'Googleでログイン', exact: true }).click();
    await page.waitForURL('https://accounts.google.com/**');
    const url = new URL(page.url());
    assert.equal(url.searchParams.get('scope'), 'openid email profile');
    assert.equal(url.searchParams.get('code_challenge_method'), 'S256');
    assert.ok(url.searchParams.get('state'));
    assert.ok(url.searchParams.get('nonce'));
    const cookie = (await context.cookies(base)).find(/* 認証開始元を照合するCookieを選び、保護属性の検証に使う。 */ c => c.name === 'oauth_browser');
    assert.equal(cookie.httpOnly, true);
    assert.equal(cookie.sameSite, 'Lax');
    await context.close();

    // ニックネーム設定画面だけを模擬会員で確認。DBへ架空のGoogle会員は作らない。
    const setup = await browser.newContext();
    const setupPage = await setup.newPage();
    setupPage.on('pageerror', /* 初回設定画面の未処理例外も収集する。 */ error => errors.push(error.message));
    let nickname = null;
    await setupPage.route('**/api/v1/me', /* 本人情報取得・公開名保存を模擬し、実DBへ架空会員を作らず初回設定を検証する。 */ async route => {
      if (route.request().method() === 'PATCH') {
        nickname = route.request().postDataJSON().displayName;
      }
      await route.fulfill({ json: { id: 42, displayName: nickname, role: 'member' } });
    });
    await setupPage.goto(`${base}/login?setup=1&next=/`);
    await setupPage.getByRole('heading', { name: '公開ニックネームの設定' }).waitFor();
    await setupPage.getByLabel('表示名').fill('公開ニックネーム');
    await setupPage.getByRole('button', { name: /ニックネームを保存して続ける/ }).click();
    await setupPage.waitForURL(`${base}/`);
    assert.equal(nickname, '公開ニックネーム');
    await setupPage.goto(`${base}/login?authError=cancelled`);
    await setupPage.getByText('Googleログインをキャンセルしました。', { exact: true }).waitFor();
    assert.deepEqual(errors, []);
    console.log('PASS: Google redirect + PKCE + HttpOnly binding cookie; nickname UI; cancellation UI; no JS errors. Actual Google consent not automated.');
  } finally { await browser.close(); }
})().catch(/* 実行エラーを表示し、CIや呼出元へ失敗を終了コードで伝える。 */ error => { console.error(error); process.exitCode = 1; });
