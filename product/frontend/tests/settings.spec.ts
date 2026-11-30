import {test,expect} from '@playwright/test'
const origin={Origin:'http://127.0.0.1:5174'}
test('pengaturan anggota memakai izin pemilik dan melindungi pemilik terakhir',async({page})=>{
 await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})
 const w=await (await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY Settings'}})).json() as {id:string}
 await page.goto(`/app/settings?workspace=${w.id}`)
 await expect(page.getByRole('heading',{name:'Pengaturan.'})).toBeVisible()
 await page.getByLabel('ID identitas').fill('00000000-0000-0000-0000-000000000003')
 await page.getByLabel('Peran anggota baru').selectOption('viewer')
 await page.getByRole('button',{name:'Tambahkan anggota'}).click()
 await expect(page.getByRole('status').filter({hasText:'Anggota ditambahkan'})).toBeVisible()
 const viewer=page.getByLabel('Peran TEST_ONLY viewer')
 await viewer.selectOption('analyst')
 await expect(page.getByRole('status').filter({hasText:'Peran anggota diperbarui'})).toBeVisible()
 await page.getByLabel('Peran TEST_ONLY owner').selectOption('viewer')
 await expect(page.getByRole('alert')).toContainText('minimal satu pemilik')
 await expect(page.getByLabel('Peran TEST_ONLY owner')).toHaveValue('owner')
 await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_viewer'}})
 await page.setViewportSize({width:390,height:844})
 await page.goto(`/app/settings?workspace=${w.id}`)
 await expect(page.getByText('Daftar dan pengelolaan anggota tersedia bagi Pemilik.')).toBeVisible()
 await expect(page.getByLabel('ID identitas')).toHaveCount(0)
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
 await page.screenshot({path:'../.local/screenshots/settings-test-only-390.png',fullPage:true})
 for(const width of [768,1440]){await page.setViewportSize({width,height:900});expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()}
})
test('pengaturan tidak menampilkan anggota ruang kerja sebelumnya setelah berpindah',async({page})=>{
 await page.request.post('/v1/dev/session',{headers:origin,data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})
 const first=await (await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY First Settings'}})).json() as {id:string}
 const second=await (await page.request.post('/v1/workspaces',{headers:origin,data:{name:'TEST_ONLY Second Settings'}})).json() as {id:string}
 await page.request.post(`/v1/workspaces/${first.id}/members`,{headers:origin,data:{subject:'00000000-0000-0000-0000-000000000003',role:'viewer'}})
 await page.route(`**/v1/workspaces/${first.id}/members`,async route=>{await new Promise(resolve=>setTimeout(resolve,1000));await route.continue()})
 await page.goto(`/app/settings?workspace=${first.id}`)
 await page.locator('.workspace-control select').first().selectOption(second.id)
 await page.locator('.sidebar').getByRole('button',{name:'Pengaturan'}).click()
 await expect(page.getByRole('heading',{name:'Anggota dan peran'})).toBeVisible()
 await expect(page.getByText('TEST_ONLY owner',{exact:true})).toBeVisible()
 await page.waitForTimeout(1200)
 await expect(page.getByText('TEST_ONLY viewer',{exact:true})).toHaveCount(0)
})
