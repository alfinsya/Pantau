// TEST_ONLY: all writes go to the guarded pantau_test backend (:8001) via test frontend (:5174).
import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'

const origin = { Origin: 'http://127.0.0.1:5174' }
async function login(page: Page, role = 'owner') {
  const response = await page.request.post('/v1/dev/session', { headers: origin, data: { access_code: 'TEST_ONLY_BROWSER_ACCESS_'+role } })
  expect(response.status()).toBe(200)
}
async function workspace(page: Page) {
  await login(page)
  const response = await page.request.post('/v1/workspaces', { headers: origin, data: { name: 'TEST_ONLY Browser '+Date.now() } })
  expect(response.status()).toBe(201)
  const item = await response.json() as { id: string }
  for (const [index, role] of [[2,'analyst'],[3,'viewer']] as const) {
    const member = await page.request.post(`/v1/workspaces/${item.id}/members`, { headers: origin, data: { subject: `00000000-0000-0000-0000-00000000000${index}`, role } })
    expect(member.status()).toBe(201)
  }
  return item.id
}
async function project(page: Page, workspaceId: string, name: string, brandName?: string) {
  const response = await page.request.post('/v1/projects', { headers: origin, data: { workspace_id: workspaceId, name } })
  expect(response.status()).toBe(201)
  const item = await response.json() as { id: string }
  if (brandName) {
    const brand = await page.request.post(`/v1/projects/${item.id}/brands`, { headers: origin, data: { name: brandName } })
    expect(brand.status()).toBe(201)
  }
  return item.id
}

test('buat proyek, validasi, brand/alias, histori, pengaturan, dan persistence melalui UI', async ({ page }) => {
  const wid = await workspace(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/app/projects?workspace=${wid}`)
  await expect(page.getByRole('heading', { name: 'Belum ada proyek', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Buat proyek', exact: true }).click()
  let dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Buat proyek', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('Nama proyek wajib')
  await dialog.getByLabel('Nama proyek').fill('TEST_ONLY Riset')
  await dialog.getByLabel('Timezone proyek').fill('Invalid/Nowhere')
  await dialog.getByRole('button', { name: 'Buat proyek', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('timezone IANA')
  await dialog.getByLabel('Timezone proyek').fill('Asia/Jakarta')
  await dialog.getByRole('button', { name: 'Buat proyek', exact: true }).click()
  await expect(page.locator('.success-notice')).toContainText('Proyek berhasil disimpan')
  await expect(page.getByRole('heading', { name: 'TEST_ONLY Riset', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Tambah brand', exact: true }).click()
  dialog = page.getByRole('dialog')
  await dialog.getByLabel('Nama brand').fill('TEST_ONLY Nusantara')
  for (const alias of ['TEST_ONLY Straße','TEST_ONLY STRASSE']) {
    await dialog.getByLabel('Alias brand').fill(alias)
    await dialog.getByRole('button', { name: 'Tambah alias', exact: true }).click()
  }
  await dialog.getByRole('button', { name: 'Tambah brand', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('Alias duplikat')
  await dialog.getByRole('button', { name: 'Hapus alias TEST_ONLY STRASSE', exact: true }).click()
  await dialog.getByRole('button', { name: 'Tambah brand', exact: true }).click()
  await expect(page.locator('.success-notice')).toContainText('Brand dan aturan berhasil disimpan')
  await page.getByRole('button', { name: 'Edit brand TEST_ONLY Nusantara', exact: true }).click()
  dialog = page.getByRole('dialog')
  await dialog.getByLabel('Nama brand').fill('TEST_ONLY Nusantara Baru')
  await dialog.getByLabel('Mode pencocokan').selectOption('confirmed_assignment')
  await dialog.getByRole('button', { name: 'Simpan aturan', exact: true }).click()
  await expect(page.getByText('Penetapan dengan konfirmasi · Aturan v2')).toBeVisible()
  await page.getByRole('button', { name: 'Histori aturan TEST_ONLY Nusantara Baru' }).click()
  dialog = page.getByRole('dialog', { name: 'Histori aturan brand' })
  await expect(dialog.getByText('Versi 1', { exact: true })).toBeVisible()
  await expect(dialog.getByText('Versi 2', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('heading', { name: 'TEST_ONLY Nusantara', exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Pengaturan proyek', exact: true }).click()
  dialog = page.getByRole('dialog')
  await dialog.getByLabel('Nama proyek').fill('TEST_ONLY Riset Baru')
  await dialog.getByLabel('Timezone proyek').fill('Asia/Makassar')
  await dialog.getByRole('button', { name: 'Simpan pengaturan' }).click()
  await expect(page.locator('.success-notice')).toContainText('Proyek berhasil disimpan')
  await page.reload()
  await expect(page.getByRole('heading', { name: 'TEST_ONLY Riset Baru', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Buka ringkasan' }).click()
  await expect(page.getByRole('heading', { name: 'TEST_ONLY Riset Baru.' })).toBeVisible()
  await expect(page.getByTestId('project-brand-context')).toContainText('TEST_ONLY Nusantara Baru')
  await expect(page.getByText('Timezone proyek: Asia/Makassar')).toBeVisible()
  await expect(page.getByText('Belum ada data mention.', { exact: false })).toBeVisible()
  await expect(page.locator('.recharts-wrapper')).toHaveCount(0)
  await page.screenshot({ path: '../.local/screenshots/m02-test-only-dashboard.png', fullPage: true })
})

test('respons brand proyek lama tidak muncul setelah pindah proyek atau workspace', async ({ page }) => {
  const wid = await workspace(page)
  const a = await project(page, wid, 'TEST_ONLY Proyek A', 'TEST_ONLY Brand A')
  const b = await project(page, wid, 'TEST_ONLY Proyek B', 'TEST_ONLY Brand B')
  await page.goto(`/app/projects/${b}/overview?workspace=${wid}`)
  await expect(page.getByTestId('project-brand-context')).toContainText('TEST_ONLY Brand B')
  let release!: () => void, started!: () => void
  const gate = new Promise<void>((resolve) => { release = resolve })
  const seen = new Promise<void>((resolve) => { started = resolve })
  await page.route(`**/v1/projects/${a}/brands`, async (route) => {
    const response = await route.fetch()
    started(); await gate
    try { await route.fulfill({ response }) } catch { /* Abort on project switch is expected. */ }
  })
  await page.getByLabel('Proyek aktif', { exact: true }).selectOption(a)
  await seen
  await expect(page.getByLabel('Brand aktif', { exact: true })).not.toContainText('TEST_ONLY Brand B')
  await page.getByLabel('Proyek aktif', { exact: true }).selectOption(b)
  await expect(page.getByTestId('project-brand-context')).toContainText('TEST_ONLY Brand B')
  release()
  await expect(page.getByLabel('Brand aktif', { exact: true })).not.toContainText('TEST_ONLY Brand A')
  const secondWorkspace = await workspace(page)
  await page.reload()
  await expect(page.getByTestId('project-brand-context')).toContainText('TEST_ONLY Brand B')
  // Desktop sidebar selector is the only visible workspace selector.
  await page.getByRole('combobox', { name: 'Ruang kerja', exact: true }).selectOption(secondWorkspace)
  await expect(page.getByRole('heading', { name: 'Belum ada proyek', exact: true })).toBeVisible()
  await expect(page.getByLabel('Brand aktif', { exact: true })).not.toContainText('TEST_ONLY Brand B')
})

for (const [width, height] of [[390,844],[768,1024],[1440,900]]) {
  test(`project/brand pembaca, keyboard dan responsive ${width}x${height}`, async ({ page }) => {
    const wid = await workspace(page)
    const pid = await project(page, wid, 'TEST_ONLY Proyek Pembaca', 'TEST_ONLY Brand Pembaca')
    await login(page, 'viewer')
    await page.setViewportSize({ width, height })
    await page.goto(`/app/projects/${pid}/settings?workspace=${wid}`)
    await expect(page.getByText('Anda memiliki akses Pembaca.', { exact: false })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'TEST_ONLY Brand Pembaca', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Tambah brand', exact: true })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Pengaturan proyek', exact: true })).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const trigger = page.getByRole('button', { name: 'Histori aturan TEST_ONLY Brand Pembaca' })
    await trigger.click()
    await expect(page.getByRole('dialog')).toContainText('Versi 1')
    await page.keyboard.press('Escape')
    await expect(trigger).toBeFocused()
    await page.screenshot({ path: `../.local/screenshots/m02-test-only-project-${width}.png`, fullPage: true })
  })
}

test('analis dapat mengubah, error server tidak menjadi feedback sukses', async ({ page }) => {
  const wid = await workspace(page)
  const pid = await project(page, wid, 'TEST_ONLY Proyek Analis')
  await login(page, 'analyst')
  await page.goto(`/app/projects/${pid}/settings?workspace=${wid}`)
  await page.getByRole('button', { name: 'Tambah brand', exact: true }).click()
  await page.getByLabel('Nama brand').fill('TEST_ONLY Brand Analis')
  await page.route(`**/v1/projects/${pid}/brands`, (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 503, contentType:'application/json', body:JSON.stringify({message:'TEST_ONLY: layanan belum tersedia.'}) }) : route.continue())
  await page.getByRole('dialog').getByRole('button', { name: 'Tambah brand', exact: true }).click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('layanan belum tersedia')
  await expect(page.getByText('Brand dan aturan berhasil disimpan.')).toHaveCount(0)
  await page.unroute(`**/v1/projects/${pid}/brands`)
  await page.getByRole('dialog').getByRole('button', { name: 'Tambah brand', exact: true }).click()
  await expect(page.locator('.success-notice')).toContainText('Brand dan aturan berhasil disimpan')
})
