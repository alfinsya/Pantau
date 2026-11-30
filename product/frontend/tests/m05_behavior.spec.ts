import {test,expect,type Page} from '@playwright/test'
const origin={Origin:'http://127.0.0.1:5174'}
async function setup(page:Page){
 await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})
 const w=await(await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY M05 behavior'}})).json() as {id:string}
 const p=await(await page.request.post('/v1/projects',{headers:origin,data:{workspace_id:w.id,name:'TEST_ONLY M05 behavior'}})).json() as {id:string}
 await page.request.post(`/v1/projects/${p.id}/brands`,{headers:origin,data:{name:'TEST_ONLY'}})
 await page.goto(`/app/projects/${p.id}/overview?workspace=${w.id}`)
 await expect(page.getByLabel('Brand aktif')).toHaveValue(/.+/)
 await page.getByLabel('Dari tanggal').fill('2026-01-01');await page.getByLabel('Sampai tanggal').fill('2026-01-02')
 return {w:w.id,p:p.id}
}
const snapshot=(id:string,partial=false)=>({id,build_status:'complete',partial_failure:partial,dataset_revision_id:'TEST_ONLY_revision',as_of:'2026-01-01T00:00:00Z',source_coverage:[],blocks:[{block_type:'overview',status:'unavailable',error_code:null,retryable:false},...(partial?[{block_type:'trend',status:'error',error_code:'TEST_ONLY_FAIL',retryable:true}]:[])]})
test('invalid range and creation failure are visible',async({page})=>{
 await setup(page)
 await page.getByLabel('Sampai tanggal').fill('2025-01-01')
 await page.getByRole('button',{name:'Terapkan filter'}).click()
 await expect(page.getByRole('alert')).toContainText('Rentang tanggal')
 await page.getByLabel('Sampai tanggal').fill('2026-01-02')
 await page.route('**/v1/projects/*/snapshots',route=>route.fulfill({status:503,json:{message:'TEST_ONLY worker failure'}}))
 await page.getByRole('button',{name:'Terapkan filter'}).click()
 await expect(page.getByRole('alert')).toContainText('TEST_ONLY worker failure')
})
test('partial error and failed retry stay visible, successful retry makes a new snapshot',async({page})=>{
 await setup(page);let posts=0;let retryPayload:Record<string,unknown>|undefined
 await page.route('**/v1/projects/*/snapshots',async route=>{if(route.request().method()==='GET')return route.fulfill({status:200,json:[]});posts++;const data=route.request().postDataJSON() as Record<string,unknown>;if(posts>1)retryPayload=data;if(posts===2)return route.fulfill({status:503,json:{message:'TEST_ONLY retry failed'}});return route.fulfill({status:202,json:{snapshot_id:posts===1?'old':'new'}})})
 await page.route('**/v1/snapshots/*',route=>route.fulfill({status:200,json:snapshot(route.request().url().endsWith('/old')?'old':'new',route.request().url().endsWith('/old'))}))
 await page.getByRole('button',{name:'Terapkan filter'}).click();await expect(page.getByText('TEST_ONLY_FAIL',{exact:false})).toBeVisible()
 await page.getByRole('button',{name:'Coba ulang snapshot'}).click();await expect(page.getByRole('alert').filter({hasText:'TEST_ONLY retry failed'})).toBeVisible();await expect(page.getByText('TEST_ONLY_FAIL',{exact:false})).toBeVisible();expect(retryPayload?.supersedes_id).toBe('old')
 await page.getByRole('button',{name:'Coba ulang snapshot'}).click();await expect(page.getByText('TEST_ONLY_FAIL',{exact:false})).toHaveCount(0);await expect(page.getByText('Ringkasan: tidak tersedia')).toBeVisible();expect(retryPayload?.supersedes_id).toBe('old')
})
test('late filter A cannot overwrite B',async({page})=>{
 await setup(page);let n=0
 await page.route('**/v1/projects/*/snapshots',async route=>{if(route.request().method()==='GET')return route.fulfill({status:200,json:[]});n++;const id=n===1?'old':'new';if(id==='old')await new Promise(r=>setTimeout(r,1500));await route.fulfill({status:202,json:{snapshot_id:id}})})
 await page.route('**/v1/snapshots/*',route=>route.fulfill({status:200,json:snapshot(route.request().url().endsWith('/old')?'old':'new')}))
 await page.getByRole('button',{name:'Terapkan filter'}).click();await page.getByLabel('Dari tanggal').fill('2026-01-02');await page.getByRole('button',{name:'Terapkan filter baru'}).click()
 await expect(page.getByText('Filter diterapkan:',{exact:false})).toContainText('2026-01-02');await page.waitForTimeout(1800);await expect(page.getByText('Filter diterapkan:',{exact:false})).toContainText('2026-01-02')
})
for(const size of [{width:1440,height:900},{width:768,height:1024},{width:390,height:844}])test(`snapshot responsive ${size.width}`,async({page})=>{await page.setViewportSize(size);await setup(page);await expect(page.getByLabel('Filter snapshot')).toBeVisible();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)})
test('project switch removes previous snapshot and inaccessible workspace is denied',async({page})=>{
 const ctx=await setup(page)
 const p2=await(await page.request.post('/v1/projects',{headers:origin,data:{workspace_id:ctx.w,name:'TEST_ONLY second project'}})).json() as {id:string}
 await page.request.post(`/v1/projects/${p2.id}/brands`,{headers:origin,data:{name:'TEST_ONLY second'}})
 await page.getByRole('button',{name:'Segarkan koneksi'}).click()
 await expect(page.getByLabel('Proyek aktif').locator('option')).toHaveCount(2)
 await expect(page.getByLabel('Brand aktif')).toHaveValue(/.+/)
 await page.getByLabel('Dari tanggal').fill('2026-01-01'); await page.getByLabel('Sampai tanggal').fill('2026-01-02')
 await page.route('**/v1/projects/*/snapshots',route=>route.fulfill({status:202,json:{snapshot_id:'old'}}))
 await page.route('**/v1/snapshots/*',route=>route.fulfill({status:200,json:snapshot('old')}))
 await page.getByRole('button',{name:'Terapkan filter'}).click();await expect(page.getByText('Ringkasan: tidak tersedia')).toBeVisible()
 await page.getByLabel('Proyek aktif').selectOption(p2.id)
 await expect(page.getByText('Ringkasan: tidak tersedia')).toHaveCount(0)
 expect((await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_viewer'}})).status()).toBe(200)
 const response=await page.request.get(`/v1/projects/${p2.id}/sources`)
 expect([403,404]).toContain(response.status())
})
test('workspace switch discards the previous snapshot',async({page})=>{
 await setup(page)
 const w=await(await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY workspace two'}})).json() as {id:string}
 await page.getByRole('button',{name:'Segarkan koneksi'}).click()
 await expect(page.getByLabel('Ruang kerja').locator(`option[value="${w.id}"]`)).toHaveCount(1)
 await expect(page.getByLabel('Brand aktif')).toHaveValue(/.+/)
 await page.getByLabel('Dari tanggal').fill('2026-01-01');await page.getByLabel('Sampai tanggal').fill('2026-01-02')
 await page.route('**/v1/projects/*/snapshots',route=>route.fulfill({status:202,json:{snapshot_id:'old'}}))
 await page.route('**/v1/snapshots/*',route=>route.fulfill({status:200,json:snapshot('old')}))
 await page.getByRole('button',{name:'Terapkan filter'}).click();await expect(page.getByText('Ringkasan: tidak tersedia')).toBeVisible()
 await page.getByLabel('Ruang kerja').selectOption(w.id)
 await expect(page.getByText('Ringkasan: tidak tersedia')).toHaveCount(0)
})

test('reset clears draft while snapshot remains labelled with applied filters',async({page})=>{
 await setup(page)
 await page.route('**/v1/projects/*/snapshots',route=>route.fulfill({status:202,json:{snapshot_id:'old'}}))
 await page.route('**/v1/snapshots/*',route=>route.fulfill({status:200,json:snapshot('old')}))
 await page.getByRole('button',{name:'Terapkan filter',exact:true}).click()
 await expect(page.getByText('Filter diterapkan:',{exact:false})).toContainText('2026-01-01')
 await page.getByRole('button',{name:'Reset isian'}).click()
 await expect(page.getByLabel('Dari tanggal')).toHaveValue('')
 await expect(page.getByText('Filter diterapkan:',{exact:false})).toContainText('2026-01-01')
})

test('invalid metric payload is rejected and another ready block remains visible',async({page})=>{
 await setup(page)
 await page.route('**/v1/projects/*/snapshots',route=>route.fulfill({status:202,json:{snapshot_id:'TEST_ONLY_metrics'}}))
 await page.route('**/v1/snapshots/TEST_ONLY_metrics',route=>route.fulfill({status:200,json:{...snapshot('TEST_ONLY_metrics'),blocks:[{block_type:'overview',status:'ready',error_code:null,retryable:false},{block_type:'sentiment',status:'ready',error_code:null,retryable:false}]}}))
 await page.route('**/v1/snapshots/TEST_ONLY_metrics/blocks/overview',route=>route.fulfill({status:200,json:{status:'ready',data:{kind:'overview',total:99,positive:1,negative:0,neutral:0,unknown:0}}}))
 await page.route('**/v1/snapshots/TEST_ONLY_metrics/blocks/sentiment',route=>route.fulfill({status:200,json:{status:'ready',data:{kind:'sentiment',positive:1,negative:0,neutral:0,unknown:0,opinionated:1,positive_share:1,negative_share:0}}}))
 await page.getByRole('button',{name:'Terapkan filter',exact:true}).click()
 await expect(page.getByRole('alert').filter({hasText:'Format hasil blok tidak sesuai'})).toBeVisible()
 await expect(page.getByText('Sentimen beropini: 1 mention',{exact:false})).toBeVisible()
 await expect(page.getByText('99',{exact:true})).toHaveCount(0)
})

test('mention content is text and unsafe evidence URL is not linked',async({page})=>{
 await setup(page)
 await page.route('**/v1/projects/*/snapshots',route=>route.fulfill({status:202,json:{snapshot_id:'TEST_ONLY_safe'}}))
 await page.route('**/v1/snapshots/TEST_ONLY_safe',route=>route.fulfill({status:200,json:snapshot('TEST_ONLY_safe')}))
 await page.route('**/v1/snapshots/TEST_ONLY_safe/mentions?*',route=>route.fulfill({status:200,json:{items:[{mention_id:'TEST_ONLY_id',mention_version_id:'TEST_ONLY_version',text:'<script>TEST_ONLY_XSS</script>',source_url:'javascript:alert(1)',published_at:'2026-01-01T00:00:00Z',ingested_at:'2026-01-01T00:00:00Z',source_name:'TEST_ONLY source',label:'unknown',method:'imported',assessment_version:1,brands:[]}],next_cursor:null}}))
 await page.getByRole('button',{name:'Terapkan filter',exact:true}).click()
 const feed=page.getByLabel('Mention terbaru')
 await expect(feed).toContainText('<script>TEST_ONLY_XSS</script>')
 await expect(feed.locator('script')).toHaveCount(0)
 await feed.getByText('Rincian provenance').click()
 await expect(feed.getByRole('link',{name:'Buka sumber eksternal'})).toHaveCount(0)
})
