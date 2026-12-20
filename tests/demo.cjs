// Optional browser regression test. Run with Playwright and its Chromium installed.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const assert = require('node:assert/strict');

(async () => {
  const server = spawn('python', ['server.py','demo','--port','0'], {stdio:['ignore','pipe','inherit']});
  let browser;
  try {
    const [line] = await once(server.stdout, 'data');
    const url = line.toString().match(/http:\/\/127\.0\.0\.1:\d+/)[0];
    browser = await chromium.launch({executablePath:process.env.CHROMIUM});
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    for (const [width,height] of [[1280,900],[390,844]]) {
      await page.setViewportSize({width,height});
      await page.goto(url);
      await page.getByText('All nine rules passed').waitFor();
      await page.locator('[name=label]').selectOption('2');
      await page.getByText('No balance change').waitFor();
      assert.equal(await page.locator('li output.bad').count(),1);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      if (width===1280) await page.screenshot({path:'build/simulation.png',fullPage:true});
      await page.getByText('Reset example').click();
      await page.getByText('All nine rules passed').waitFor();
      await page.locator('[name=cost]').fill('120');
      await page.getByText(/Shared 50 → 30/).waitFor();
      console.log(width,'passed');
    }
  } finally {
    if(browser) await browser.close();
    server.kill();
  }
})().catch(err=>{console.error(err);process.exitCode=1});
