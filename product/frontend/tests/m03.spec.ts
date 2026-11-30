// TEST_ONLY: fixtures and worker use pantau_test, never the normal application database.
import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
const origin = { Origin: 'http://127.0.0.1:5174' }
async function setup(page: Page, withSource = false) {
  expect((await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})).status()).toBe(200)
  const workspace = await (await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY Import '+Date.now()}})).json() as {id:string}
  await page.request.post(`/v1/workspaces/${workspace.id}/members`,{headers:origin,data:{subject:'00000000-0000-0000-0000-000000000003',role:'viewer'}})
  const p = await (await page.request.post('/v1/projects',{headers:origin,data:{workspace_id:workspace.id,name:'TEST_ONLY Proyek CSV'}})).json() as {id:string}
  if(withSource) expect((await page.request.post(`/v1/projects/${p.id}/sources`,{headers:origin,data:{name:'TEST_ONLY sumber',provider:'TEST_ONLY'}})).status()).toBe(201)
  await page.goto(`/app/projects/${p.id}/sources?workspace=${workspace.id}`)
  await expect(page.getByRole('heading',{name:'Impor CSV',exact:true})).toBeVisible()
  return {p:p.id,w:workspace.id}
}
const valid = 'text,published_at,external_id\nTEST_ONLY mention,2026-01-01T00:00:00Z,TEST_ONLY_1\n'
async function file(page: Page, content: string) {
  await page.getByLabel('File CSV',{exact:true}).setInputFiles({name:'TEST_ONLY.csv',mimeType:'text/csv',buffer:Buffer.from(content)})
  await page.getByRole('button',{name:'Validasi & preview',exact:true}).click()
}
test('unggah, timezone, preview aman, konfirmasi, worker, hasil dan histori',async({page})=>{
  const {p,w}=await setup(page)
  await expect(page.getByText('Belum ada impor pada proyek ini.',{exact:false})).toBeVisible()
  await page.getByRole('button',{name:'Tambah sumber',exact:true}).click()
  const dialog=page.getByRole('dialog')
  await dialog.getByLabel('Nama sumber',{exact:true}).fill('TEST_ONLY sumber milik test')
  await dialog.getByLabel('Provider / pemilik data',{exact:true}).fill('TEST_ONLY fixture')
  await dialog.getByLabel('Catatan hak penggunaan',{exact:true}).fill('TEST_ONLY hanya pengujian terisolasi')
  await dialog.getByRole('button',{name:'Simpan sumber',exact:true}).click()
  await expect(dialog).toHaveCount(0)
  const data='text,published_at,external_id\n"TEST_ONLY <img src=x onerror=alert(1)>",2026-01-01T07:00:00,TEST_ONLY_1\n"TEST_ONLY <img src=x onerror=alert(1)>",2026-01-01T07:00:00,TEST_ONLY_1\n,invalid,TEST_ONLY_2\n'
  await file(page,data)
  await expect(page.getByText('Ada timestamp tanpa offset.',{exact:false})).toBeVisible()
  await expect(page.getByRole('button',{name:'Lanjut ke konfirmasi',exact:true})).toBeDisabled()
  await page.getByLabel('Timezone impor',{exact:true}).fill('Asia/Jakarta')
  await page.getByRole('button',{name:'Validasi & preview',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Preview validasi',exact:true})).toBeVisible()
  await expect(page.getByRole('table').filter({hasText:'Teks (maks.'})).toContainText('TEST_ONLY <img')
  expect(await page.locator('.import-preview img').count()).toBe(0)
  expect(await page.request.get(`/v1/projects/${p}/imports`).then(r=>r.json())).toEqual([])
  await page.getByRole('button',{name:'Lanjut ke konfirmasi',exact:true}).click()
  await page.getByRole('dialog').getByRole('button',{name:'Jalankan impor',exact:true}).click()
  const status=page.getByRole('region',{name:'Status impor',exact:true})
  await expect(status.getByText('Selesai',{exact:true})).toBeVisible({timeout:20000})
  await expect(status.locator('.import-counts')).toContainText('Baris diterima1Duplikat1Ditolak1')
  await expect(status).toContainText('TEXT_REQUIRED')
  await page.screenshot({path:'../.local/screenshots/m03-test-only-import-desktop.png',fullPage:true})
  await page.reload()
  await page.getByRole('button',{name:'Lihat hasil impor',exact:true}).click()
  await expect(page.getByRole('region',{name:'Status impor'})).toContainText('Impor selesai')
  await page.goto(`/app/projects/${p}/overview?workspace=${w}`)
  await expect(page.getByText('Data impor tersimpan.',{exact:false})).toBeVisible()
  await expect(page.locator('.recharts-wrapper')).toHaveCount(0)
})
test('error schema tidak memublikasikan, drag-drop, template header dan mobile',async({page})=>{
  await page.setViewportSize({width:390,height:844})
  const {p}=await setup(page,true)
  const download=page.waitForEvent('download')
  await page.getByRole('link',{name:'Unduh template kosong',exact:true}).click()
  const d=await download
  const stream=await d.createReadStream();const chunks:Buffer[]=[]
  for await(const chunk of stream!) chunks.push(Buffer.from(chunk))
  expect(Buffer.concat(chunks).toString().trim().split(/\r?\n/)).toHaveLength(1)
  await file(page,'text\nTEST_ONLY invalid schema\n')
  await expect(page.getByRole('alert')).toContainText('Wajib ada text')
  expect(await page.request.get(`/v1/projects/${p}/imports`).then(r=>r.json())).toEqual([])
  const transfer=await page.evaluateHandle(content=>{const dt=new DataTransfer();dt.items.add(new File([content],'TEST_ONLY_drag.csv',{type:'text/csv'}));return dt},valid)
  await page.locator('.drop-zone').dispatchEvent('drop',{dataTransfer:transfer})
  await expect(page.getByText('TEST_ONLY_drag.csv',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Validasi & preview',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Preview validasi',exact:true})).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.screenshot({path:'../.local/screenshots/m03-test-only-import-mobile.png',fullPage:true})
})
test('Pembaca melihat histori tanpa form unggah atau pengelolaan sumber',async({page})=>{
  const {p,w}=await setup(page,true)
  await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_viewer'}})
  await page.goto(`/app/projects/${p}/sources?workspace=${w}`)
  await expect(page.getByText('Anda memiliki akses Pembaca.',{exact:false})).toBeVisible()
  await expect(page.getByLabel('File CSV',{exact:true})).toHaveCount(0)
  await expect(page.getByRole('button',{name:'Tambah sumber',exact:true})).toHaveCount(0)
  await expect(page.getByRole('heading',{name:'Histori impor',exact:true})).toBeVisible()
})
test('job gagal dan worker belum tersedia memberi panduan, tidak menjadi sukses',async({page})=>{
  const {p}=await setup(page,true)
  await file(page,valid)
  await page.route(`**/v1/projects/${p}/imports`,route=>route.request().method()==='POST' ? route.fulfill({status:202,contentType:'application/json',body:JSON.stringify({batch_id:'TEST_ONLY_batch',job_id:'TEST_ONLY_job',status:'queued'})}):route.continue())
  let failed=false
  await page.route('**/v1/jobs/TEST_ONLY_job',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({id:'TEST_ONLY_job',batch_id:'TEST_ONLY_batch',status:failed?'failed':'queued',progress:0,attempts:failed?4:0,message:failed?'TEST_ONLY worker gagal.':'TEST_ONLY menunggu worker.',error_code:failed?'TRANSIENT_DATABASE_ERROR':null,waiting_for_worker:true,accepted_count:0,duplicate_count:0,rejected_count:0})}))
  await page.route(`**/v1/projects/${p}/imports/TEST_ONLY_batch/issues`,route=>route.fulfill({status:200,contentType:'application/json',body:'[]'}))
  await page.getByRole('button',{name:'Lanjut ke konfirmasi',exact:true}).click()
  await page.getByRole('dialog').getByRole('button',{name:'Jalankan impor',exact:true}).click()
  const status=page.getByRole('region',{name:'Status impor'})
  await expect(status).toContainText('Pastikan proses worker lokal berjalan')
  failed=true
  await page.getByRole('button',{name:'Segarkan status',exact:true}).click()
  await expect(status).toContainText('TRANSIENT_DATABASE_ERROR')
  await expect(status.getByText('Selesai',{exact:true})).toHaveCount(0)
})
