// Local navigation and a conservative geometric field of view. A bearing is
// never evidence of having recognised an object in an image.
import {pickTargets, furniture, anchors} from '../public/home-layout.js';
import {trees,bushes} from '../public/coast-layout.js';
import {floorLevel} from '../public/lower-layout.js';
import {walls,freeGround,straight} from '../public/walkways.js';
import {eyeFrame,rad,wrap} from '../public/sight.js';
const short=x=>Math.round(x*1000)/1000;
const pair=p=>p.map(short);
const length=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
const blossoms=bushes.filter(b=>b[5]).map(([x,z,r])=>[x,z,r*1.38,r]);
const named={...pickTargets,'卧床':[11.4,1.32,.61,.95],'圣诞树':[7.86,.54,.81,.37],
  '水晶球':[8.70,1.82,.93,.14],'菜园':[6.49,-3.6,.42,.42],'西草地':[-2.86,5.64,.22,.21],
  '后草坡':[6.6,-8.6,.18,.18],'木台':[16.42,3.78,.53,.85],'伞座':[15.46,-5.42,.8,.58],
  '熟食店':[19.6,1.94,1.55,.52],'暖柜':[20,4.21,1.01,.55],'甜品店':[18.2,-2.02,1.61,.53],
  '甜品柜':[18.68,-4.3,1.02,.56],'全景窗':[8.25,14.42,1.54,.45],'海底长椅':[10.92,11.36,.54,.78],
  '玻璃楼梯':[3.62,9,.67,.43]};
export const landmarks=Object.freeze([...Object.keys(named),'花丛','树']);
const foliage=trees.map(([x,z,h])=>[x,z,h*.72,.45]);
const items=Object.entries(named).concat(blossoms.map(p=>['花丛',p]),foliage.map(p=>['树',p]));
const namedGround={'菜园':[6.49,-3.6],'熟食店':[19.13,1.94],'甜品店':[17.35,-2.02],
  '全景窗':[8.25,13.50],'木台':[16.42,4.43],'西草地':[-2.1,5.8],'后草坡':[6.6,-8.6],
  '伞座':[14.71,-4.84],'玻璃楼梯':[3.62,8.59],'书桌':[9.46,2.99],'卧床':[9.98,1.32]};
const solidWalls=[...walls,[0,0,13.2,0],[0,0,0,5.75],[0,6.74,0,7.6],[13.2,0,13.2,8.2],
  [4.14,9.15,12.55,9.15],[4.14,9.15,4.14,12.38],[4.14,13.61,4.14,14.55]];
// A ray to a known item may terminate on the wall or in that item's own mesh.
function hits(a,b,rect){
  let t0=.001,t1=.999;
  for(let j=0;j<2;j++){
    const dist=b[j]-a[j],min=rect[j]-.008,max=rect[j+2]+.008;
    if(Math.abs(dist)<1e-7){if(a[j]<min||a[j]>max)return null;continue;}
    const p=(min-a[j])/dist,q=(max-a[j])/dist;
    t0=Math.max(t0,Math.min(p,q));t1=Math.min(t1,Math.max(p,q));
    if(t0>t1)return null;
  }
  return t0;
}
const acrossWall=(a,b)=>solidWalls.some(r=>{
  const t=hits(a,b,r);
  return t!=null && (1-t)*length(a,b)>.04;
});
const heights={fridge:1.91,wardrobe:2.27,shelf:1.98,water:1.31,sofa:.98,tv:1.56,
  deliCounter:1.04,deliShowcase:1.33,bakeryCounter:1.1,bakeryShowcase:1.27,
  counter:1,sideCounter:1,desk:.8,bed:.6,vanity:.86,washer:1.03,coffee:.41,dining:.81};
const blocks=Object.entries(heights).map(([k,h])=>{
  const [x,z,w,d]=furniture[k];return [[x-w/2,z-d/2,x+w/2,z+d/2],h];
});
export function projected(f,[x,y,z]){
  const [X,Y,Z]=f.pos,dx=x-X,dy=y-Y,dz=z-Z;
  const depth=f.dir[0]*dx+f.dir[1]*dy+f.dir[2]*dz;
  if(depth<.09)return null;
  const yaw=f.yaw*rad,tilt=f.pitch*rad,scale=Math.tan(f.fov*rad/2)*depth;
  const u=(dx*Math.cos(yaw)+dz*Math.sin(yaw))/(scale*16/9);
  const v=(dy*Math.cos(tilt)-(dx*Math.sin(yaw)-dz*Math.cos(yaw))*Math.sin(tilt))/scale;
  if(Math.max(Math.abs(u),Math.abs(v))>.985)return null;
  return {u,v,depth};
}
export function openRay(f,[x,y,z]){
  const [X,Y,Z]=f.pos,a=[X,Z],b=[x,z];
  if(acrossWall(a,b))return false;
  for(const [box,height] of blocks){
    if(x>=box[0]-.01&&x<=box[2]+.01&&z>=box[1]-.01&&z<=box[3]+.01)continue;
    const t=hits(a,b,box);
    if(t!=null&&Y+(y-Y)*t<height)return false;
  }
  return true;
}
const point=([x,z,y])=>[x,floorLevel(x,z)+y,z];
function nearest(h,name){
  if(Object.hasOwn(named,name))return named[name];
  if(Object.hasOwn(anchors,name))return [...anchors[name].pos,.82,.52];
  const group=name==='花丛'?blossoms:name==='树'?foliage:null;
  if(!group?.length)throw Error('不认识这个地标，可用 room_status 查地图名称。');
  return group.reduce((p,q)=>length(h.pos,p)<=length(h.pos,q)?p:q);
}
export function aim(f,[x,y,z]){
  const dx=x-f.pos[0],dy=y-f.pos[1],dz=z-f.pos[2];
  const yaw=wrap(Math.atan2(dx,-dz)/rad), pitch=Math.max(-85,Math.min(85,Math.atan2(dy,Math.hypot(dx,dz))/rad));
  return 'to '+short(yaw)+' '+short(pitch);
}
export function turnTarget(h,s,now,value){
  const m=String(value||'').trim().match(/^at\s+(\S+)$/);
  return m?aim(eyeFrame(h,s,now),point(nearest(h,m[1]))):value;
}
function beside(h,name,side){
  const p=nearest(h,name);
  if(!side&&Object.hasOwn(namedGround,name)&&freeGround(namedGround[name]))return namedGround[name].slice();
  const from=Math.atan2(h.pos[1]-p[1],h.pos[0]-p[0]);
  // With -Z north, left of the approach is clockwise from the radial vector.
  const base=from+({left:Math.PI/2,right:-Math.PI/2,behind:Math.PI}[side]||0);
  let best=null,score=Infinity;
  for(const shift of [0,15,-15,30,-30,45,-45,60,-60,...(side?[]:[90,-90,120,-120,150,-150,180])]){
    const t=base+shift*rad;
    for(const space of [.38,.60,.84,1.09,1.38]){
      const d=p[3]+space,cost=space+Math.abs(shift)*.012;
      if(cost>=score)continue;
      const q=pair([p[0]+Math.cos(t)*d,p[1]+Math.sin(t)*d]);
      if(Math.abs(floorLevel(...q)-floorLevel(p[0],p[1]))>.8||acrossWall(q,p)||!freeGround(q))continue;
      best=q;score=cost;
    }
  }
  if(!best)throw Error('目标这一侧没有落脚处，原路线不变。可换一侧或用 near '+name+'。');
  return best;
}
const offsets={forward:0,right:90,back:180,left:-90};
const step=(pos,yaw,dist)=>pair([pos[0]+Math.sin(yaw*rad)*dist,pos[1]-Math.cos(yaw*rad)*dist]);
export function walkingPoint(h,s,now,value){
  const input=String(value||'').trim();
  if(input==='resume'){
    if(!s.walkChoice?.pos)throw Error('目前没有暂停的散步路线。');
    return s.walkChoice.pos.slice();
  }
  let m=input.match(/^(-?\d{1,3}(?:\.\d{1,6})?)\s*[,，]\s*(-?\d{1,3}(?:\.\d{1,6})?)$/);
  if(m)return [+m[1],+m[2]];
  if((m=input.match(/^(forward|back|left|right)\s+(\d{1,2}(?:\.\d{1,3})?)$/))&&+m[2]>0)
    return step(h.pos,eyeFrame(h,s,now).yaw+offsets[m[1]],+m[2]);
  if((m=input.match(/^near\s+(\S+)$/)))return beside(h,m[1]);
  if((m=input.match(/^around\s+(\S+)\s+(left|right|behind)$/)))return beside(h,m[1],m[2]);
  throw Error('散步可填 forward 1.5、x,z、near 书架、around 茶几 left 或 resume。');
}
export function navigation(s,h,now){
  if(h.asleep)return {};
  const f=eyeFrame(h,s,now),near=[],visible=[],seen=new Set(),p=h.pos;
  for(const [name,m] of items){
    const d=length(p,m);
    if(d<4)near.push([name,d]);
    if(d>12||d<.18||seen.has(name))continue;
    if((name==='树'||name==='花丛')&&nearest(h,name)!==m)continue;
    const xyz=point(m),screen=projected(f,xyz);
    if(!screen||!openRay(f,xyz))continue;
    seen.add(name);
    visible.push([name,screen.u,d]);
  }
  const directions=[];
  for(const [i,key] of ['前','右','后','左'].entries()){
    let n=0;
    for(const dist of [.35,.7,1,1.5,2,3]){
      const q=step(p,f.yaw+i*90,dist);
      if(!straight(p,q)||!freeGround(q))break;
      n=dist;
    }
    if(n)directions.push(key+n+'米');
  }
  return {pos:pair(p),ways:directions,near:[...new Set(near.sort((a,b)=>a[1]-b[1]).map(a=>a[0]))].slice(0,6),
    possible:visible.sort((a,b)=>a[2]-b[2]).slice(0,5).map(([name,u,d])=>
      (u<-.23?'左':u>.23?'右':'前')+name+'约'+d.toFixed(1)+'米'),
    pending:s.walkChoice?.name||'',number:s.work?.number||'',map:landmarks};
}
