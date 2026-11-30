import { test, expect } from '@playwright/test'
for (const width of [390,768,1440]) test(`landing responsive ${width}`, async ({page}) => {
 await page.setViewportSize({width,height:900})
 await page.goto('/tentang-pantau')
 await expect(page.getByRole('heading',{name:'Setiap percakapan punya konteks.'})).toBeVisible()
 await expect(page.getByText('ILUSTRASI ALUR KERJA',{exact:true})).toBeVisible()
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
 await expect(page.getByRole('link',{name:'Buka aplikasi'})).toHaveAttribute('href','/')
 await expect(page.locator('meta[name="description"]')).toHaveAttribute('content',/CSV/)
 await expect(page.locator('meta[property="og:title"]')).toHaveAttribute('content',/Pantau/)
 await page.getByText('Apakah Pantau memantau media sosial secara langsung?').click()
 await expect(page.getByText('Belum. Versi lokal memakai data CSV', {exact:false})).toBeVisible()
 if(width===390){await page.getByText('Menu',{exact:true}).click();await expect(page.getByRole('navigation',{name:'Navigasi situs mobile'})).toBeVisible();await page.getByText('Menu',{exact:true}).click()}
 await page.screenshot({path:`../.local/screenshots/landing-${width}.png`,fullPage:true})
})
for (const [section,heading] of [['fitur','Fitur yang menjaga konteks'],['solusi','Konteks untuk berbagai tim'],['tentang','Tentang Pantau'],['harga','Informasi harga'],['kontak','Kontak']]) test(`public route ${section}`, async ({page}) => {
 await page.goto(`/${section}`)
 await expect(page.getByRole('heading',{name:heading,level:1})).toBeVisible()
 await expect(page).toHaveTitle(new RegExp(heading))
 await expect(page.locator('meta[property="og:title"]')).toHaveAttribute('content',new RegExp(heading))
 await expect(page.getByRole('link',{name:'Buka aplikasi'})).toHaveAttribute('href','/')
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
})
test('home remains separate from application',async({page})=>{await page.goto('/home');await expect(page.getByRole('heading',{name:'Setiap percakapan punya konteks.'})).toBeVisible()})
