// TEST_ONLY fixtures: isolated pantau_test API/worker; no writes to the normal app.
import { test,expect } from '@playwright/test'
import type {Page} from '@playwright/test'
const origin={Origin:'http://127.0.0.1:5174'}
async function setup(page:Page,importData=true){
  expect((await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})).status()).toBe(200)
  const w=await(await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY Review '+Date.now()}})).json() as {id:string}
  expect((await page.request.post(`/v1/workspaces/${w.id}/members`,{headers:origin,data:{subject:'00000000-0000-0000-0000-000000000003',role:'viewer'}})).status()).toBe(201)
  const p=await(await page.request.post('/v1/projects',{headers:origin,data:{workspace_id:w.id,name:'TEST_ONLY Review'}})).json() as {id:string}
  const source=await(await page.request.post(`/v1/projects/${p.id}/sources`,{headers:origin,data:{name:'TEST_ONLY source',provider:'TEST_ONLY'}})).json() as {id:string}
  expect((await page.request.post(`/v1/projects/${p.id}/brands`,{headers:origin,data:{name:'TEST_ONLY'}})).status()).toBe(201)
  const manualBrand=await(await page.request.post(`/v1/projects/${p.id}/brands`,{headers:origin,data:{name:'TEST_ONLY manual',match_mode:'confirmed_assignment'}})).json() as {id:string}
  if(importData){
    const response=await page.request.post(`/v1/projects/${p.id}/imports`,{headers:{...origin,'Idempotency-Key':'TEST_ONLY_'+crypto.randomUUID()},multipart:{source_id:source.id,schema_version:'1',file:{name:'TEST_ONLY.csv',mimeType:'text/csv',buffer:Buffer.from('text,published_at,external_id,sentiment\nTEST_ONLY <script>text</script>,2026-01-01T00:00:00Z,TEST_ONLY_1,\n')}}})
    expect(response.status()).toBe(202)
    const job=await response.json() as {job_id:string}
    await expect.poll(async()=>{const r=await page.request.get('/v1/jobs/'+job.job_id);return (await r.json() as {status:string}).status},{timeout:25000}).toBe('succeeded')
  }
  await page.goto(`/app/projects/${p.id}/review?workspace=${w.id}`)
  await expect(page.getByRole('heading',{name:'Tinjauan sentimen & brand',exact:true})).toBeVisible()
  return {p:p.id,w:w.id,brand:manualBrand.id}
}
test('label CSV unknown, koreksi manual, histori dan revisi historis tetap pinned',async({page})=>{
  await page.setViewportSize({width:1440,height:900})
  await setup(page)
  await expect(page.getByText('Belum diketahui',{exact:true})).toBeVisible()
  await expect(page.getByText('Label dari CSV · Penilaian v1',{exact:true})).toBeVisible()
  await expect(page.getByTestId('dataset-revision')).toHaveText('Revisi 1')
  expect(await page.locator('.mention-text script').count()).toBe(0)
  await page.getByRole('button',{name:'Koreksi sentimen',exact:true}).click()
  await page.getByRole('dialog').getByLabel('Label sentimen',{exact:true}).selectOption('negative')
  await page.getByRole('button',{name:'Simpan koreksi manual',exact:true}).click()
  await expect(page.getByTestId('dataset-revision')).toHaveText('Revisi 2')
  await expect(page.getByText('Negatif',{exact:true})).toBeVisible()
  await expect(page.getByText('Koreksi manual · Penilaian v2',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Riwayat penilaian',exact:true}).click()
  const dialog=page.getByRole('dialog')
  await expect(dialog).toContainText('Penilaian v1 · Belum diketahui')
  await expect(dialog).toContainText('Penilaian v2 · Negatif')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button',{name:'Riwayat penilaian',exact:true})).toBeFocused()
  await page.getByRole('button',{name:'Tinjau asosiasi brand',exact:true}).click()
  await page.getByRole('dialog').getByRole('checkbox').check()
  await page.getByRole('button',{name:'Konfirmasi evaluasi & penetapan',exact:true}).click()
  await expect(page.getByTestId('dataset-revision')).toHaveText('Revisi 3')
  await expect(page.locator('.review-brand-list')).toContainText('TEST_ONLY manual')
  const options=await page.getByLabel('Lihat revisi',{exact:true}).locator('option').allTextContents()
  const oldIndex=options.findIndex(t=>t.startsWith('Revisi 1 ·'))
  await page.getByLabel('Lihat revisi',{exact:true}).selectOption({index:oldIndex})
  await expect(page.getByText('Belum diketahui',{exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'Koreksi sentimen',exact:true})).toHaveCount(0)
  await expect(page.locator('.review-brand-list')).not.toContainText('TEST_ONLY manual')
  await page.evaluate(()=>window.scrollTo(0,0))
  await page.screenshot({path:'../.local/screenshots/m04-test-only-review-desktop.png',fullPage:true})
})
test('Pembaca, mobile, provenance dan keyboard histori',async({page})=>{
  const {p,w}=await setup(page)
  await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_viewer'}})
  await page.setViewportSize({width:390,height:844})
  await page.goto(`/app/projects/${p}/review?workspace=${w}`)
  await expect(page.getByText('Akses Pembaca:',{exact:false})).toBeVisible()
  await expect(page.getByRole('button',{name:'Koreksi sentimen',exact:true})).toHaveCount(0)
  await expect(page.getByText('Tidak tersedia',{exact:true}).first()).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.getByText('Lineage sumber dan penilaian',{exact:true}).click()
  await page.screenshot({path:'../.local/screenshots/m04-test-only-review-mobile.png',fullPage:true})
})
test('tanpa dataset dan loading/error tidak menjadi hasil palsu',async({page})=>{
  const {p}=await setup(page,false)
  await expect(page.getByRole('heading',{name:'Belum ada mention untuk ditinjau',exact:true})).toBeVisible()
  await expect(page.locator('.mention-review')).toHaveCount(0)
  await page.route(`**/v1/projects/${p}/review-mentions`,async route=>{await new Promise(resolve=>setTimeout(resolve,500));await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({message:'TEST_ONLY database belum tersedia.'})})})
  await page.getByRole('button',{name:'Muat ulang tinjauan',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('Memuat provenance')
  await expect(page.getByRole('alert')).toContainText('TEST_ONLY database belum tersedia.')
  await expect(page.locator('.mention-review')).toHaveCount(0)
})
test('konflik dan forbidden koreksi ditampilkan tanpa sukses',async({page})=>{
  await setup(page)
  let code=409
  await page.route('**/v1/mentions/*/sentiment-assessments',route=>route.fulfill({status:code,contentType:'application/json',body:JSON.stringify({message:code===409?'TEST_ONLY penilaian sudah berubah.':'TEST_ONLY izin dicabut.'})}))
  await page.getByRole('button',{name:'Koreksi sentimen',exact:true}).click()
  await page.getByRole('button',{name:'Simpan koreksi manual',exact:true}).click()
  await expect(page.getByRole('dialog')).toContainText('Tutup form dan muat ulang')
  await expect(page.getByRole('button',{name:'Simpan koreksi manual',exact:true})).toBeDisabled()
  await page.getByRole('button',{name:'Batal',exact:true}).click()
  code=403
  await page.getByRole('button',{name:'Koreksi sentimen',exact:true}).click()
  await page.getByRole('button',{name:'Simpan koreksi manual',exact:true}).click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('izin dicabut')
  await expect(page.getByTestId('dataset-revision')).toHaveText('Revisi 1')
  await expect(page.locator('.success-notice')).toHaveCount(0)
})
