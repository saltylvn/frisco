// Re-render the brand images: node docs/brand/render.js
const {chromium}=require('playwright');
const {pathToFileURL}=require('url');
const jobs=[
  // [source html, view, width, height, output, deviceScaleFactor]
  ['frisco-proof-visuals.html','social',1280,640,'frisco-social-preview.png',1],
  ['frisco-proof-visuals.html','project',1600,1200,'frisco-project-4x3@2x.png',2],
  ['frisco-visuals.html','social',1280,640,'frisco-social-architecture.png',1],
  ['frisco-visuals.html','project',1600,1200,'frisco-project-architecture-4x3@2x.png',2],
  ['social-pipeline.html','',1280,640,'frisco-social-pipeline.png',1],
];
(async()=>{const b=await chromium.launch();
for(const [src,v,w,h,f,d] of jobs){
  const p=await b.newPage({viewport:{width:w,height:h},deviceScaleFactor:d});
  await p.goto(pathToFileURL(__dirname+'/'+src).href+'?v='+v);
  await p.evaluate(()=>document.fonts.ready);await p.waitForTimeout(300);
  const [sh,ch]=await p.evaluate(()=>{const r=document.getElementById('root')||document.body;return [r.scrollHeight,r.clientHeight]});
  console.log(f, sh>ch?'OVERFLOW':'ok');
  await p.screenshot({path:__dirname+'/'+f});await p.close();
}
await b.close()})();
