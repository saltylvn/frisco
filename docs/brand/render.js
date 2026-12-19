const {chromium}=require('playwright');
(async()=>{const b=await chromium.launch();
for(const [v,w,h,f] of [['pipeline',1280,640,'frisco-social-preview.png'],['social',1280,640,'frisco-social-architecture.png'],['project',1600,1200,'frisco-project-4x3@2x.png']]){
const p=await b.newPage({viewport:{width:w,height:h},deviceScaleFactor:f.includes('@2x')?2:1});
await p.goto(require('url').pathToFileURL(__dirname+(v==='pipeline'?'/social-pipeline.html':'/frisco-visuals.html')).href+'?v='+v);await p.evaluate(()=>document.fonts.ready);await p.waitForTimeout(300);
const ov=await p.evaluate(()=>{const r=document.getElementById('root')||document.body;return [r.scrollHeight,r.clientHeight,[...document.querySelectorAll('.card')].filter(c=>c.scrollHeight>c.clientHeight+1).length]});
console.log(f,ov);await p.screenshot({path:__dirname+'/'+f});await p.close()}
await b.close()})();
