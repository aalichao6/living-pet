const {app, BrowserWindow, protocol, session} = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const net = require('node:net');

const [folder, view] = process.argv.slice(2,4);
if (!['sphere','people','time'].includes(view)) process.exit(2);
protocol.registerSchemesAsPrivileged([{scheme:'starsea',privileges:{standard:true,secure:true}}]);
for (const key of ['appData','userData','sessionData','logs','crashDumps','temp']) {
  const location=path.join(folder,key);
  fs.mkdirSync(location,{recursive:true});
  app.setPath(key,location);
}
app.commandLine.appendSwitch('disk-cache-dir',path.join(folder,'cache'));
app.commandLine.appendSwitch('disable-background-networking');
app.commandLine.appendSwitch('disable-breakpad');
app.commandLine.appendSwitch('use-angle','swiftshader');
app.commandLine.appendSwitch('enable-unsafe-swiftshader');
app.commandLine.appendSwitch('force-device-scale-factor','1');
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
const timeout=setTimeout(()=>app.exit(3),17500);
let phase=10;

async function photograph() {
  const chunks=[];
  const local=net.createConnection({host:'127.0.0.1',port:Number(process.env.STARSEA_PORT)});
  local.write(process.env.STARSEA_KEY);
  delete process.env.STARSEA_KEY;
  delete process.env.STARSEA_PORT;
  for await (const chunk of local) chunks.push(chunk);
  const html=Buffer.concat(chunks);
  if(!html.length){app.exit(20);return;}
  phase=11;
  const isolated=session.fromPartition('sea-capture',{cache:false});
  const address='starsea://local/chart';
  isolated.protocol.handle('starsea',req=>req.url===address
    ? new Response(html,{headers:{'Content-Type':'text/html;charset=utf-8','Cache-Control':'no-store'}})
    : new Response(null,{status:404}));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:details.url!==address}));
  phase=12;
  const win=new BrowserWindow({width:1080,height:660,useContentSize:true,show:false,
    webPreferences:{session:isolated,sandbox:true,contextIsolation:true,nodeIntegration:false,backgroundThrottling:false}});
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  phase=13;
  await win.loadURL(address);
  phase=14;
  const js=expr=>win.webContents.executeJavaScript(expr);
  if(!await js("!!document.getElementById('sky')")){app.exit(21);return;}
  // Give the normal viewer the entire frame. Its sidebar, tooltips, names and
  // memory excerpts never appear in the visual model's input.
  await win.webContents.insertCSS(`body{overflow:hidden!important;visibility:hidden!important}
    #sky,#sky canvas,#sky .gpu-group,#sky .gpu-date-label{visibility:visible!important}
    #sky{position:fixed!important;inset:0!important;width:100vw!important;height:100vh!important;z-index:20000!important}
    #sky .gpu-node-label,#sky .gpu-center-label,#sky .gpu-group>strong,#sky .gpu-group>span:not(.gpu-date-label),#tip,.sky-top,#sky-empty{display:none!important}`,{cssOrigin:'user'});
  phase=16;
  await js(`document.getElementById('${view}-tab').click();
    document.getElementById('reduce-motion').checked || document.getElementById('reduce-motion').click();
    window.dispatchEvent(new Event('resize'));`);
  phase=15;
  const ready=await js(`(async()=>{
    await document.fonts.ready;
    await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
    const d=globalThis.starseaRenderInfo?.(), r=document.getElementById('sky').getBoundingClientRect();
    return d?.state==='ready' && !d.contextLost && d.memoryStars>0 && d.frames>0 &&
      document.getElementById('${view}-tab').getAttribute('aria-pressed')==='true' &&
      r.left===0 && r.top===0 && Math.abs(r.width-innerWidth)<2 && Math.abs(r.height-innerHeight)<2;
  })()`);
  if(!ready)throw Error('Chart unavailable');
  const safe=await js(`[...document.querySelectorAll('body *')].every(el=>{
    if(['SCRIPT','STYLE','OPTION'].includes(el.tagName))return true;
    if(!el.getClientRects().length || getComputedStyle(el).visibility!=='visible')return true;
    const text=[...el.childNodes].filter(node=>node.nodeType===3).map(node=>node.textContent.trim()).join('');
    return !text ||
      (el.classList.contains('gpu-date-label') && (text==='未提供日期'||/^[0-9年月日./…—–\\s-]+$/.test(text)));
  })`);
  if(!safe)throw Error('Chart includes text');
  for(let i=0;i<5;i++){
    await delay(140);
    const image=await win.webContents.capturePage();
    const bitmap=image.resize({width:200}).toBitmap();
    let dark=0, bright=0;
    for(let k=0;k<bitmap.length;k+=4){
      const lum=Math.max(bitmap[k],bitmap[k+1],bitmap[k+2]);
      if(lum<93)dark++;
      if(lum>105)bright++;
    }
    if(dark>bitmap.length*.10 && bright>=4){
      fs.writeFileSync(path.join(folder,'chart.jpg'),image.toJPEG(92));
      return;
    }
  }
  throw Error('Blank capture');
}
app.whenReady().then(photograph).then(()=>{clearTimeout(timeout);app.exit(0);},error=>{
  // Fixed diagnostic codes only. No page content or memory is logged.
  const codes={'Chart unavailable':4,'Blank capture':5,'Chart includes text':6};
  app.exit(codes[error.message]||phase);
});
