import {test,expect} from '@playwright/test'
const origin={Origin:'http://127.0.0.1:5174'}
for (const size of [{width:390,height:844},{width:768,height:1024},{width:1440,height:900}]) test(`snapshot charts at ${size.width}`,async({page})=>{
 await page.setViewportSize(size)
 await page.emulateMedia({reducedMotion:'reduce'})
 expect((await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})).status()).toBe(200)
 const w=await (await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY M05'}})).json() as {id:string}
 const p=await (await page.request.post('/v1/projects',{headers:origin,data:{workspace_id:w.id,name:'TEST_ONLY M05'}})).json() as {id:string}
 const source=await (await page.request.post(`/v1/projects/${p.id}/sources`,{headers:origin,data:{name:'TEST_ONLY source',provider:'TEST_ONLY'}})).json() as {id:string}
 await page.request.post(`/v1/projects/${p.id}/brands`,{headers:origin,data:{name:'TEST_ONLY'}})
 const response=await page.request.post(`/v1/projects/${p.id}/imports`,{headers:{...origin,'Idempotency-Key':'TEST_ONLY_'+crypto.randomUUID()},multipart:{source_id:source.id,schema_version:'1',file:{name:'TEST_ONLY.csv',mimeType:'text/csv',buffer:Buffer.from('text,published_at,external_id,sentiment\nTEST_ONLY example,2026-01-01T00:00:00Z,TEST_ONLY_1,positive\n')}}})
 expect(response.status()).toBe(202)
 const job=await response.json() as {job_id:string}
 await expect.poll(async()=>{const r=await page.request.get('/v1/jobs/'+job.job_id);return (await r.json() as {status:string}).status},{timeout:25000}).toBe('succeeded')
 await page.goto(`/app/projects/${p.id}/overview?workspace=${w.id}`)
 await expect(page.getByLabel('Brand aktif')).toHaveValue(/.+/)
 await page.getByLabel('Dari tanggal').fill('2026-01-01')
 await page.getByLabel('Sampai tanggal').fill('2026-01-02')
 await page.getByRole('button',{name:'Terapkan filter'}).click()
 await expect(page.getByLabel('Filter snapshot')).toContainText('Ringkasan: tersedia',{timeout:25000})
 await expect(page.getByLabel('Filter snapshot')).toContainText('Status: selesai')
 await expect(page.getByText('Grafik menunggu data')).toHaveCount(0)
 await expect(page.getByText('Total mention', {exact:true})).toBeVisible()
 await expect(page.getByText('Jumlah mention per hari', {exact:false})).toContainText('Asia/Jakarta')
 await expect(page.getByText('Sentimen per hari - jumlah mention')).toBeVisible()
 await expect(page.getByText('Distribusi sentimen - jumlah mention')).toBeVisible()
 await expect(page.getByText('Jumlah per sentimen')).toBeVisible()
 await expect(page.locator('.analytics-chart .recharts-wrapper > svg')).toHaveCount(3)
 await expect(page.locator('.analytics-chart .recharts-line')).toHaveCount(1)
 await expect(page.locator('.analytics-chart .recharts-legend-wrapper')).toContainText('Belum diketahui')
 await page.getByText('Tabel data tren').focus()
 await page.keyboard.press('Enter')
 await expect(page.locator('details[open]')).toBeVisible()
 await expect(page.locator('details tbody tr').first()).toContainText('2026-01-01')
 await expect(page.locator('details tbody tr').first().locator('td')).toHaveText(['2026-01-01','1','1','0','0','0'])
 await expect(page.locator('details tbody tr').nth(1).locator('td')).toHaveText(['2026-01-02','0','0','0','0','0'])
 await page.getByRole('button',{name:'Lihat mention 2026-01-01'}).click()
 await expect(page.getByLabel('Mention terbaru')).toContainText('TEST_ONLY example')
 await expect(page.getByLabel('Mention terbaru')).toContainText('Tanggal 2026-01-01')
 await page.getByRole('button',{name:'Tampilkan seluruh periode'}).click()
 await page.locator('.recharts-bar-rectangle').first().hover()
 await expect(page.locator('.recharts-tooltip-wrapper').filter({hasText:'Mention'})).toContainText('Mention')
 await expect(page.locator('.recharts-tooltip-wrapper').filter({hasText:'Mention'})).toContainText('1')
 await page.locator('.recharts-bar-rectangle').first().click()
 await expect(page.getByLabel('Mention terbaru')).toContainText('Tanggal 2026-01-01')
 
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
})


 test('snapshot feed paginates test data without rendering imported HTML',async({page})=>{
 const origin={Origin:'http://127.0.0.1:5174'}
 await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})
 const w=await (await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY feed'}})).json() as {id:string}
 const p=await (await page.request.post('/v1/projects',{headers:origin,data:{workspace_id:w.id,name:'TEST_ONLY feed'}})).json() as {id:string}
 const source=await (await page.request.post(`/v1/projects/${p.id}/sources`,{headers:origin,data:{name:'TEST_ONLY feed',provider:'TEST_ONLY'}})).json() as {id:string}
 await page.request.post(`/v1/projects/${p.id}/brands`,{headers:origin,data:{name:'TEST_ONLY'}})
 const rows=Array.from({length:21},(_,i)=>`TEST_ONLY <script>item${i}</script>,2026-01-01T00:00:00Z,TEST_ONLY_${i},positive`).join('\n')
 const imported=await page.request.post(`/v1/projects/${p.id}/imports`,{headers:{...origin,'Idempotency-Key':'TEST_ONLY_'+crypto.randomUUID()},multipart:{source_id:source.id,schema_version:'1',file:{name:'TEST_ONLY.csv',mimeType:'text/csv',buffer:Buffer.from('text,published_at,external_id,sentiment\n'+rows+'\n')}}})
 expect(imported.status()).toBe(202)
 const job=await imported.json() as {job_id:string}
 await expect.poll(async()=>{const r=await page.request.get('/v1/jobs/'+job.job_id);return (await r.json() as {status:string}).status},{timeout:25000}).toBe('succeeded')
 await page.goto(`/app/projects/${p.id}/overview?workspace=${w.id}`)
 await expect(page.getByLabel('Brand aktif')).toHaveValue(/.+/)
 await page.getByLabel('Dari tanggal').fill('2026-01-01');await page.getByLabel('Sampai tanggal').fill('2026-01-01')
 await page.getByRole('button',{name:'Terapkan filter',exact:true}).click()
 const feed=page.getByLabel('Mention terbaru')
 await expect(feed.locator('ol > li')).toHaveCount(20)
 expect(await feed.locator('script').count()).toBe(0)
 await feed.getByRole('button',{name:'Muat lebih banyak'}).click()
 await expect(feed.locator('ol > li')).toHaveCount(21)
 await expect(feed.getByRole('button',{name:'Muat lebih banyak'})).toHaveCount(0)
 })

test('viewer can reopen a saved snapshot for the selected brand',async({page})=>{
 const origin={Origin:'http://127.0.0.1:5174'}
 await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})
 const w=await (await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY viewer snapshot'}})).json() as {id:string}
 await page.request.post(`/v1/workspaces/${w.id}/members`,{headers:origin,data:{subject:'00000000-0000-0000-0000-000000000003',role:'viewer'}})
 const p=await (await page.request.post('/v1/projects',{headers:origin,data:{workspace_id:w.id,name:'TEST_ONLY viewer'}})).json() as {id:string}
 const source=await (await page.request.post(`/v1/projects/${p.id}/sources`,{headers:origin,data:{name:'TEST_ONLY source',provider:'TEST_ONLY'}})).json() as {id:string}
 const brand=await (await page.request.post(`/v1/projects/${p.id}/brands`,{headers:origin,data:{name:'TEST_ONLY'}})).json() as {id:string}
 const csv='text,published_at,external_id,sentiment\nTEST_ONLY example,2026-01-01T00:00:00Z,TEST_ONLY_1,positive\n'
 const imported=await page.request.post(`/v1/projects/${p.id}/imports`,{headers:{...origin,'Idempotency-Key':'TEST_ONLY_'+crypto.randomUUID()},multipart:{source_id:source.id,schema_version:'1',file:{name:'TEST_ONLY.csv',mimeType:'text/csv',buffer:Buffer.from(csv)}}})
 const job=await imported.json() as {job_id:string}
 await expect.poll(async()=>{const r=await page.request.get('/v1/jobs/'+job.job_id);return (await r.json() as {status:string}).status},{timeout:25000}).toBe('succeeded')
 const created=await page.request.post(`/v1/projects/${p.id}/snapshots`,{headers:{...origin,'Idempotency-Key':'TEST_ONLY_'+crypto.randomUUID()},data:{start_date:'2026-01-01',end_date:'2026-01-01',timezone:'Asia/Jakarta',brand_ids:[brand.id],block_types:['overview']}})
 expect(created.status()).toBe(202)
 const sid=(await created.json() as {snapshot_id:string}).snapshot_id
 await expect.poll(async()=>{const r=await page.request.get('/v1/snapshots/'+sid);return (await r.json() as {build_status:string}).build_status},{timeout:25000}).toBe('complete')
 await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_viewer'}})
 await page.goto(`/app/projects/${p.id}/overview?workspace=${w.id}`)
 await expect(page.getByLabel('Snapshot tersimpan').locator(`option[value="${sid}"]`)).toHaveCount(1)
 await page.getByLabel('Snapshot tersimpan').selectOption(sid)
 await expect(page.getByLabel('Mention terbaru')).toContainText('TEST_ONLY example')
 await expect(page.getByRole('button',{name:'Terapkan filter',exact:true})).toBeDisabled()
})
