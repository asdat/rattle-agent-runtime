// Run with Playwright available to Node. All traffic stays inside a mock origin.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const html=fs.readFileSync('web/team.html','utf8')
function workflow(name,phase,caller){
 const open=phase!=='idle'
 return {
  name,phase,paused:false,cursor:4,failure_threshold:'2',
  state:{personal:'75',shared:'50',last:open?'2':'0',pending:open?'1':'0',completed:'0',failures:'0'},
  tickets:[2,5].map((ticket,i)=>({
   ticket:String(ticket),tool:'format_report',cost:'25',caller,approved:false,
   risk:i?'9':'1',threshold:'5',stage:String(i+1),
   arguments_json:'{"title":"<svg onload=alert(1)>","number":18446744073709551615}'
  })),
  events:[{seq:4,kind:'deny',ticket:'5',caller,time:1800000000,blocked:['breaker']}],
  totals:{grant:Number(open),deny:1},spent:open?'25':'0'
 }
}
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM})
 try{
  for(const width of [390,1280]){
   const page=await browser.newPage({viewport:{width,height:900}})
   page.setDefaultTimeout(4000)
   const errors=[],posts=[]
   const flows=[workflow('reports','unknown','10'),workflow('weekly-export','idle','23')]
   flows[1].state.personal='10'
   flows[1].state.shared='18446744073709551615'
   page.on('pageerror',err=>errors.push(err.message))
   await page.route('**/*',async r=>{
    const req=r.request(),url=new URL(req.url())
    assert.equal(url.origin,'https://console.test')
    if(url.pathname==='/')return r.fulfill({contentType:'text/html',body:html})
    const role=req.headers().authorization.slice(7)
    if(url.pathname==='/v1/status')return r.fulfill({json:{role,caller:'100',workflows:flows}})
    assert.equal(role,'operator')
    const body=req.postDataJSON()
    posts.push([url.pathname,body])
    if(['/v1/reports/pause','/v1/reports/resume'].includes(url.pathname)){
     flows[0].paused=!flows[0].paused
     flows[0].cursor++
     return r.fulfill({json:{kind:url.pathname.split('/').pop()}})
    }
    if(url.pathname.endsWith('/success')){
     flows[0].phase='idle';flows[0].cursor++
     return r.fulfill({json:{kind:'success'}})
    }
    return r.fulfill({status:409,json:{error:'changed'}})
   })
   const click=name=>page.getByRole('button',{name,exact:true}).click()
   const login=async role=>{
    await page.getByLabel('Access token').fill(role)
    await click('Connect')
   }
   await page.goto('https://console.test/#weekly-export/5')
   await login('operator')
   await page.locator('#name').getByText('weekly-export').waitFor()
   assert.equal(posts.length,0)
   assert.equal(await page.locator('tbody tr[style]').count(),1)
   await click('Sign out')
   await page.goto('https://console.test/')
   await login('agent')
   await page.getByText(/Agent credentials/).waitFor()
   await login('auditor')
   await page.getByText(/Outcome unknown/).waitFor()
   assert.equal(await page.getByRole('button',{name:/Record|Review|Pause workflow|Resume workflow/}).count(),0)
   await click('Sign out')
   await login('operator')
   await page.getByText(/Outcome unknown/).waitFor()
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   await page.screenshot({path:'build/team'+width+'.png',fullPage:true})
   assert.equal(await page.locator('#usage').getAttribute('aria-valuetext'),'25 of 150 spent')
   await click('Pause workflow')
   await click('Cancel')
   assert.equal(posts.length,0)
   await click('Pause workflow')
   await page.getByRole('checkbox').check()
   await click('Confirm pause')
   await page.getByText('Review paused',{exact:true}).waitFor()
   assert.equal(await page.getByRole('button',{name:'Review',exact:true}).count(),0)
   await click('Resume workflow')
   await page.getByRole('checkbox').check()
   await click('Confirm resume')
   await page.getByText(/revision 6/).waitFor()
   assert.deepEqual(posts.splice(0),[['/v1/reports/pause',{ticket:'0',cursor:4}],['/v1/reports/resume',{ticket:'0',cursor:5}]])
   await click('Record success')
   assert((await page.locator('pre').textContent()).includes('18446744073709551615'))
   assert.equal(await page.locator('svg').count(),0)
   await page.locator('dialog button.primary').click()
   assert.equal(posts.length,0)
   await page.getByRole('checkbox').check()
   await page.locator('dialog button.primary').click()
   await page.getByText(/revision 7/).waitFor()
   await page.getByRole('button',{name:/weekly-export/}).click()
   await click('Decision log')
   await page.getByText('breaker',{exact:true}).waitFor()
   await page.getByRole('searchbox').fill('absent')
   await page.getByText('No matching records').waitFor()
   await click('Tickets')
   await click('Needs approval (1)')
   assert.equal(await page.locator('tbody tr').count(),1)
   await click('Review')
   assert.match(await page.locator('#impact').textContent(),/10 private and 15 shared credits would be used. 18,446,744,073,709,551,600 would remain/)
   await page.getByRole('checkbox').check()
   await click('Approve ticket')
   await page.getByText(/workflow changed/).waitFor()
   assert.deepEqual(posts,[['/v1/reports/success',{ticket:'2',cursor:6}],['/v1/weekly-export/approve',{ticket:'5',cursor:4}]])
   assert.equal(await page.locator('#key').inputValue(),'')
   assert.deepEqual(errors,[])
   await page.close()
   console.log(width,'passed')
  }
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
