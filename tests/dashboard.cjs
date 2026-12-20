const {chromium}=require('playwright')
const {spawn}=require('node:child_process')
const assert=require('node:assert/strict')
const {once}=require('node:events')
const {pathToFileURL}=require('node:url')
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM})
 const child=spawn('.venv/bin/python',['-c',`
import tempfile,sys,time
from pathlib import Path
from dashboard import run
from gateway import authorize,setup,operator
from config_io import load
with tempfile.TemporaryDirectory() as d:
 p=Path(d)/'demo.db'
 cmd=[sys.executable,str(Path('examples/upstream.py').resolve())]
 setup(p,load('examples/policy.yaml'),cmd)
 for ticket,caller in [(2,11),(2,10),(5,10)]:
  authorize(p,ticket,caller,int(time.time()),cmd)
  if ticket==2 and caller==10: operator(p,'success',2)
 operator(p,'approve',5)
 authorize(p,5,10,int(time.time()),cmd)
 try: run(p,0)
 except KeyboardInterrupt: pass
`],{stdio:['ignore','pipe','inherit']})
 try {
  const [url]=await once(child.stdout,'data')
  const page=await browser.newPage()
  page.setDefaultTimeout(5000)
  for(const width of [390,1280]){
   await page.setViewportSize({width,height:840})
   await page.goto(pathToFileURL('build/site/guide.html').href)
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   await page.goto(String(url).trim())
   await page.getByText(/Live ·/).waitFor()
   assert(!page.url().includes('#'))
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   await page.getByText('Ticket 5 · Outcome unknown').waitFor()
   await page.locator('summary').click()
   await page.getByText('gateway.py reconcile 5 OUTCOME --reference REF').waitFor()
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   if(width===1280)await page.screenshot({path:'build/dashboard.png',fullPage:true})
   await page.locator('select').selectOption('deny')
   assert.equal(await page.locator('tbody tr').count(),2)
  }
 } finally {child.kill('SIGINT');await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
