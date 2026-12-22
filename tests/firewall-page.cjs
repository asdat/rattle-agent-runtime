const assert = require('node:assert/strict')
const { chromium } = require('playwright')
const fs = require('node:fs/promises')
const path = require('node:path')

async function test() {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH})
  try {
    const page = await browser.newPage()
    const base = 'https://example.test/'
    let offline = false
    await page.route('**/*', async route => {
      const file = route.request().url().slice(base.length)
      if (!['firewall.html','rules.wasm'].includes(file) || (offline && file==='rules.wasm')) {
        return route.abort()
      }
      return route.fulfill({body:await fs.readFile(path.join('build/site', file)),
        contentType:file.endsWith('wasm')?'application/wasm':'text/html; charset=utf-8'})
    })
    await page.goto(base+'firewall.html')
    await page.waitForSelector('fieldset:enabled', {timeout:5000})
    for (const width of [1440,390,320]) {
      await page.setViewportSize({width,height:900})
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      if (process.env.PREVIEW) await page.screenshot({path:'build/page-'+width+'.png',fullPage:true})
    }
    for (const data of ['0','1','2']) for(const ticket of ['0','2']) for(const approval of ['0','1','2']){
      for(const [id,value] of Object.entries({data,ticket,approval})) await page.selectOption('#'+id,value)
      const allowed=data==='0' && ticket==='0' && approval==='2'
      assert.equal(await page.textContent('#state'),allowed?'Passed':'Blocked')
      const msg=await page.textContent('output')
      assert.equal(msg.includes('public data'),data!=='0')
      assert.equal(msg.includes('already used'),ticket==='2')
      assert.equal(msg.includes('needs approval'),approval!=='2')
    }
    offline=true
    await page.reload()
    await page.waitForSelector('#state:text("Offline")',{timeout:5000})
    assert(await page.isDisabled('#data'))
    console.log('18 rule combinations, 3 viewport widths and unavailable WASM passed')
  } finally { await browser.close() }
}
test().catch(error=>{console.error(error);process.exitCode=1})
