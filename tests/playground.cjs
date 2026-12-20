const {chromium} = require('playwright')
const assert = require('node:assert/strict')
;(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM})
  try {
    const page=await browser.newPage()
    page.setDefaultTimeout(7500)
    for (const width of [390,1280]){
      await page.setViewportSize({width,height:900})
      await page.goto(process.argv[2] || 'https://asdat.github.io/rattle-agent-runtime/')
      const allow=page.getByText('All twelve rules passed')
      await allow.waitFor()
      await page.locator('[name=risk]').fill('5')
      await page.getByText('No balance change').waitFor()
      await page.locator('[name=approval]').selectOption('1')
      await page.getByText('No balance change').waitFor()
      await page.locator('[name=approval]').selectOption('2')
      await allow.waitFor()
      await page.locator('[name=caller]').fill('11')
      await page.getByText('No balance change').waitFor()
      await page.getByText('Reset example').click()
      await allow.waitFor()
      assert.equal(await page.locator('li').count(),12)
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
      console.log(width,'passed')
    }
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
