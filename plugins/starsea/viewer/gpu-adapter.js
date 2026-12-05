// Scene composition and hit testing remain deterministic; all graphical marks use WebGL2.
let lastGPUFrame=null;
const overlayLayer=$('gpu-overlay');
const colorCache=new Map();
function rgb(hex){if(!colorCache.has(hex))colorCache.set(hex,[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255));return colorCache.get(hex);}
function gpuNotice(message){$('gpu-notice').textContent=message;$('gpu-notice').hidden=!message;}
function initializeGPU(){
  try{
    gpuRenderer=new StarseaGPURenderer(cv,{
      onContextLost:error=>{overlayLayer.replaceChildren();if(error){rendererState='unavailable';rendererError=String(error.message||error);gpuNotice('图形渲染恢复失败，已切换到列表。请重新打开页面重试。');for(const id of ['sphere-tab','people-tab','time-tab'])$(id).disabled=true;setView('list');}else{rendererState='lost';gpuNotice('图形渲染暂时中断，正在等待恢复。可切换列表继续查看。');}},
      onContextRestored:()=>{rendererState='ready';updateRendererNotice();dirty=true;if(view!=='list')resize();}
    });
    rendererState='ready';updateRendererNotice();return true;
  }catch(error){rendererState='unavailable';rendererError=String(error.message||error);gpuNotice('此浏览器暂时无法启用 WebGL2。已切换列表；请检查浏览器硬件加速后重新打开。');
    for(const id of ['sphere-tab','people-tab','time-tab'])$(id).disabled=true;
    $('renderer-status').textContent='列表模式';return false;
  }
}
function updateRendererNotice(){
  const info=gpuRenderer.diagnostics();
  $('renderer-status').textContent=info.softwareRenderer?'WebGL2 · 软件渲染':'WebGL2';
  gpuNotice(info.softwareRenderer?'当前浏览器以软件方式运行 WebGL2。开启浏览器硬件加速后可使用显卡渲染。':'');
}
function appendLine(lines,ax,ay,bx,by,color){lines.push({ax,ay,bx,by,color});}
function circleLines(lines,x,y,r,color,segments=56){for(let i=0;i<segments;i++){const a=i*Math.PI*2/segments,b=(i+1)*Math.PI*2/segments;appendLine(lines,x+Math.cos(a)*r,y+Math.sin(a)*r,x+Math.cos(b)*r,y+Math.sin(b)*r,color);}}
function gatherWave(positions,lines,particles){
  if(!wave||reducedMotion)return;
  const time=frameTime-wave.start;if(time>1550){wave=null;updateMotion();return;}
  for(const s of wave.segments){const u=(time-(s.hop-1)*560)/560;if(u<0||u>1)continue;const a=positions.get(s.a),b=positions.get(s.b);if(!a||!b)continue;const p=edgePoint(a,b,u);particles.push({...p,r:2.4,color:rgb('#b6d4f8'),alpha:Math.sin(u*Math.PI)*.9});}
  for(const[id,arrival]of wave.arrivals){const age=time-arrival;if(age<0||age>430)continue;const p=positions.get(id);if(!p)continue;circleLines(lines,p.x,p.y,(p.r||6)+4+age/430*15,[.75,.86,1,(1-age/430)*.8]);}
}
function drawOverlay(center){
  const fragment=document.createDocumentFragment();
  for(const group of groupDecor){
    const panel=document.createElement('div');panel.className='gpu-group'+(group.time?' is-time':'');
    Object.assign(panel.style,{left:group.x+'px',top:group.y+'px',width:group.w+'px',height:group.h+'px'});
    if(group.time){const label=document.createElement('span');label.className='gpu-date-label';label.textContent=group.label;panel.append(label);}
    else{const title=document.createElement('strong'),sub=document.createElement('span');title.textContent=group.label+' · '+group.count;sub.textContent=group.sub;panel.append(title,sub);}
    fragment.append(panel);
  }
  if(center){const label=document.createElement('span');label.className='gpu-center-label';label.textContent=(typeof DATA!=='undefined'&&DATA.bot_name)?DATA.bot_name:'小宠';Object.assign(label.style,{left:center.x+'px',top:center.y+19+'px'});fragment.append(label);}
  const candidates=projected.filter(p=>p.n===selected||p.n===hovered||(query&&hits.has(p.n.id))).sort((a,b)=>(b.n===selected)-(a.n===selected)||(b.n===hovered)-(a.n===hovered)||a.depth-b.depth).slice(0,query?5:2);
  const placed=[];
  for(const p of candidates){
    const y=p.y-p.r-29,estimated=Math.min(185,Math.max(72,p.n._text.slice(0,12).length*12+16));
    const x=Math.max(estimated/2+8,Math.min(W-estimated/2-8,p.x)),box={l:x-estimated/2,r:x+estimated/2,t:y,b:y+23};
    if(y<76||placed.some(b=>b.l<box.r&&b.r>box.l&&b.t<box.b&&b.b>box.t))continue;
    placed.push(box);const label=document.createElement('span');label.className='gpu-node-label';
    label.textContent=p.n._text.replace(/\s+/g,' ').slice(0,12)+(p.n._text.length>12?'…':'');
    Object.assign(label.style,{left:x+'px',top:y+'px',maxWidth:estimated+'px'});fragment.append(label);
  }
  overlayLayer.replaceChildren(fragment);
}
function draw(){
  if(!gpuRenderer||rendererState!=='ready'||!W||!H)return;
  const stars=[],lines=[],particles=[];let center=null;groupDecor=[];
  if(view==='sphere'){
    projected=visible.map(n=>Object.assign({n},project(n._x,n._y,n._z))).sort((a,b)=>b.depth-a.depth);
    for(const radius of [.36,.68,.98])for(let i=0;i<96;i++){
      const a=i/96*Math.PI*2,b=(i+1)/96*Math.PI*2,pa=project(Math.cos(a)*radius,0,Math.sin(a)*radius),pb=project(Math.cos(b)*radius,0,Math.sin(b)*radius);
      appendLine(lines,pa.x,pa.y,pb.x,pb.y,[.44,.58,.76,.10]);
    }
    center=project(0,0,0);
  }else projected=planarPositions();
  const positions=new Map(projected.map(p=>[p.n.id,p]));
  for(const link of visibleLinks){
    const a=positions.get(link.a),b=positions.get(link.b);if(!a||!b)continue;
    const attached=selected&&(selected.id===link.a||selected.id===link.b),related=query&&(hits.has(link.a)||hits.has(link.b));
    const color=attached?[.68,.80,.96,.72]:related?[.57,.75,.96,.44]:query?[.46,.60,.78,.055]:[.46,.60,.78,.16];
    let previous=a;for(let i=1;i<=24;i++){const next=edgePoint(a,b,i/24);appendLine(lines,previous.x,previous.y,next.x,next.y,color);previous=next;}
  }
  if(flowOn&&!reducedMotion)for(const link of visibleLinks.slice(0,7)){
    const a=positions.get(link.a),b=positions.get(link.b);if(!a||!b)continue;const u=(frameTime/7200+seedOf(link.a+'|'+link.b))%1,p=edgePoint(a,b,u);
    particles.push({...p,r:1.6,color:rgb('#9fbede'),alpha:.5*Math.sin(u*Math.PI)});
  }
  for(const p of projected){
    const n=p.n,isSelected=selected===n,isHover=hovered===n,inactive=n._status!=='active',matched=!!query&&hits.has(n.id),dimmed=!!query&&!matched,weight=Number(n.weight)||0;
    const radius=Math.max(view==='sphere'?4:3.5,(3.6+Math.max(0,Math.min(1,weight))*3.9)*p.scale*(view==='sphere'?Math.sqrt(zoom):1));p.hit=Math.max(13,radius+6);p.r=radius;
    const near=(1-p.depth)/2,alpha=(inactive?.48:Math.min(.95,.63+near*.30))*(dimmed?.17:1);
    stars.push({x:p.x,y:p.y,r:radius,color:rgb(palette[n.origin]||'#91a5bd'),alpha:isSelected?1:alpha,flags:{pin:n.pin,unverified:n.unverified,superseded:n._status==='superseded',archived:n._archived,selected:isSelected,matched,hover:isHover,ember:n.star==='ember'}});
  }
  if(center){
    // Preserve the existing warm central core and its restrained breathing ring.
    const pulse=reducedMotion?1:1+Math.sin(frameTime/900)*.10;
    stars.push({x:center.x,y:center.y,r:3.1,color:rgb('#ffdb9a'),alpha:1,flags:{center:true}});
    circleLines(lines,center.x,center.y,11*pulse,[1,.86,.65,.62]);
  }
  gatherWave(positions,lines,particles);
  lastGPUFrame={width:W,height:H,dpr,time:reducedMotion?0:frameTime,view,stars,lines,particles};
  try{gpuRenderer.render(lastGPUFrame);drawOverlay(center);dirty=false;}
  catch(error){rendererError=String(error.message||error);rendererState='unavailable';gpuNotice('图形渲染未能继续，已切换到列表。可重新打开页面重试。');for(const id of ['sphere-tab','people-tab','time-tab'])$(id).disabled=true;setView('list');}
}
globalThis.starseaRenderInfo=()=>gpuRenderer?{...gpuRenderer.diagnostics(),state:rendererState,error:rendererError,memoryStars:projected.length}: {api:null,state:rendererState,error:rendererError};
