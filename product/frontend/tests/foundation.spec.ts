// TEST_ONLY integration/viewport checks. No business records or fake metrics are inserted.
import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const local = resolve('../.local')
const file = process.env.PANTAU_TEST_ACCESS_CODE ? undefined : readdirSync(local).find((name) => /^access-[0-9a-f-]+\.txt$/.test(name))
if (!file && !process.env.PANTAU_TEST_ACCESS_CODE) throw new Error('Buat identitas pengembangan lokal sebelum pemeriksaan browser.')
const accessCode = process.env.PANTAU_TEST_ACCESS_CODE ?? readFileSync(resolve(local, file!), 'utf8').trim()

async function enter(page: Page) {
  const response = await page.request.post('/v1/dev/session', {
    headers: { Origin: process.env.PANTAU_TEST_ACCESS_CODE ? 'http://127.0.0.1:5174' : 'http://127.0.0.1:5173' }, data: { access_code: accessCode },
  })
  expect(response.status()).toBe(200)
  await page.goto('/app/overview')
  await expect(page.getByRole('heading', { name: 'Ringkasan analitik.' })).toBeVisible()
  await expect(page.getByText('Grafik menunggu data')).toBeVisible()
}

test('halaman masuk pengembang berbahasa Indonesia', async ({ page }) => {
  await page.goto('/dev-login')
  await expect(page.getByRole('heading', { name: 'Akses pengembang lokal' })).toBeVisible()
  await expect(page.getByLabel('Kode akses pengembangan')).toHaveAttribute('type', 'password')
  await expect(page.getByRole('button', { name: 'Buka ruang kerja' })).toBeDisabled()
  await page.screenshot({ path: '../.local/screenshots/masuk-desktop.png', fullPage: true })
})

for (const [width, height] of [[390, 844], [768, 1024], [1440, 900], [720, 450]]) {
  test(`shell tanpa data, dialog keyboard dan layout ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await enter(page)
    await expect(page.getByText('Belum ada data mention.', { exact: false })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await expect(page.locator('.recharts-wrapper')).toHaveCount(0)
    const trigger = page.getByRole('button', { name: 'Panduan import CSV' })
    await trigger.click()
    const dialog = page.getByRole('dialog', { name: 'Persiapan dataset CSV' })
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('link', { name: 'Unduh template header CSV' })).toHaveAttribute('download', 'mentions_template.csv')
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(trigger).toBeFocused()
    if (width < 900) {
      const menu = page.getByRole('button', { name: 'Buka menu navigasi' })
      await menu.click()
      await expect(page.getByRole('dialog', { name: 'Menu navigasi' })).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(menu).toBeFocused()
    }
    await page.screenshot({ path: `../.local/screenshots/dashboard-${width}x${height}.png`, fullPage: true })
  })
}

test('error API tidak disamakan dengan dataset kosong', async ({ page }) => {
  await page.route('**/v1/workspaces', (route) => route.fulfill({ status: 503, contentType: 'application/json',
    body: JSON.stringify({ code: 'TEST_ONLY_UNAVAILABLE', message: 'Database belum dapat diakses.' }) }))
  const response = await page.request.post('/v1/dev/session', {
    headers: { Origin: process.env.PANTAU_TEST_ACCESS_CODE ? 'http://127.0.0.1:5174' : 'http://127.0.0.1:5173' }, data: { access_code: accessCode },
  })
  expect(response.status()).toBe(200)
  await page.goto('/app/overview')
  await expect(page.getByRole('alert')).toContainText('Database belum dapat diakses.')
  await expect(page.getByText('Grafik menunggu data')).toHaveCount(0)
})

test('reduced motion dan template tanpa data buatan', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await enter(page)
  expect(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches)).toBe(true)
  const canonical = readFileSync(resolve('../templates/mentions_template.csv'), 'utf8').trim()
  const template = await page.request.get('/mentions_template.csv')
  expect(await template.text()).toBe(canonical + '\n')
  expect(canonical.split(/\r?\n/)).toHaveLength(1)
})

test('logout kembali ke login dan sesi yang telah habis juga dapat ditutup', async ({ page }) => {
  await enter(page)
  await page.getByRole('button', { name: 'Keluar dari sesi lokal' }).click()
  await expect(page.getByRole('heading', { name: 'Masuk ke Pantau' })).toBeVisible()
  await enter(page)
  await page.route('**/v1/session', route => route.request().method() === 'DELETE'
    ? route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ message: 'Sesi berakhir.' }) })
    : route.continue())
  await page.getByRole('button', { name: 'Keluar dari sesi lokal' }).click()
  await expect(page.getByRole('heading', { name: 'Masuk ke Pantau' })).toBeVisible()
})
