// Run via python -m tests.team_live, which creates the workflow and temporary operator.
const {chromium}=require('playwright')
const fs=require('node:fs')
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM})
 try{
  const page=await browser.newPage()
  page.setDefaultTimeout(7500)
  await page.goto('http://127.0.0.1:'+process.env.TEST_PORT+'/')
  await page.locator('#key').fill(fs.readFileSync(0,'utf8'))
  await page.getByText('Connect',{exact:true}).click()
  await page.getByRole('button',{name:new RegExp(process.env.TEST_WORKFLOW)}).click()
  await page.getByText(/Outcome unknown/).waitFor()
  for(const name of ['Pause workflow','Record success','Resume workflow','Review']){
   await page.getByRole('button',{name,exact:true}).click()
   await page.getByRole('checkbox').check()
   await page.locator('#confirm').click()
   await page.locator('dialog').waitFor({state:'hidden'})
   if(name==='Pause workflow')await page.getByText('Review paused',{exact:true}).waitFor()
   if(name==='Record success')await page.getByText(/revision 4/).waitFor()
   if(name==='Resume workflow')await page.getByText(/revision 5/).waitFor()
  }
  await page.getByText('Approved',{exact:true}).waitFor()
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
