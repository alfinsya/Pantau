import {test,expect} from '@playwright/test'
test('OSM tiles are served to browser',async({page})=>{
 await page.request.post('/v1/dev/session',{headers:{Origin:'http://127.0.0.1:5174'},data:{access_code:'TEST_ONLY_BROWSER_ACCESS_owner'}})
 await page.goto('/app/sentiment')
 await page.getByRole('tab',{name:'Geografis'}).click()
 await expect.poll(()=>page.locator('img.leaflet-tile').evaluateAll(els=>els.filter(e=>(e as HTMLImageElement).naturalWidth>0).length),{timeout:20000}).toBeGreaterThan(0)
 await page.screenshot({path:'../.local/rc-evidence/geographic-leaflet-osm-loaded.png',fullPage:true})
})
