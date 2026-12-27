// Planar footprints of the outdoor landscape. Heights are in coast-layout.js.
// The gardening worker and the viewer use the same gate and crop coordinates.
import {coastLimits,banks,bushes,trees,deckX,deckZ} from './coast-layout.js';
import {plots,shopWalk,deliWalk,bakery,deli} from './home-layout.js';
export const outdoorRooms=[
  {id:'lookout',name:'看海木台',bounds:[15.05,2.51,17.79,4.84]},
  {id:'patio',name:'遮阳伞座',bounds:[14.07,-6.82,16.85,-4.02]},
  {id:'west',name:'西侧草地',bounds:[-8.4,-11,0,8.25]},
  {id:'east',name:'东侧草地',bounds:[13.2,-11,28.5,8.25]},
  {id:'north',name:'菜园后草坡',bounds:[0,-11,13.2,-7.4]}
];
export const clearances={
  deck_approach:[deckX,4.43],tea_left:[14.71,-4.84],tea_right:[16.21,-4.84]
};
export const outsideSpots={
  lookout:{bench:{pos:[deckX,3.78],label:'看海木台长椅',pose:'sit',elev:.402,facing:180,access:'deck_approach'}},
  patio:{west:{pos:[14.71,-5.42],label:'伞下西座',pose:'sit',elev:.51,facing:90,access:'tea_left'},
    east:{pos:[16.21,-5.42],label:'伞下东座',pose:'sit',elev:.51,facing:270,access:'tea_right'}}
};
export const rectangles=[];
const rect=(x,z,X,Z,pad=.19)=>rectangles.push([x-pad,z-pad,X+pad,Z+pad]);
const box=(x,z,w,d,pad)=>rect(x-w/2,z-d/2,x+w/2,z+d/2,pad);
rect(0,-.045,13.2,9,.255);
for(const s of [bakery,deli])rect(s.x0,s.z0,s.x1,s.z1,.26);
for(const x of [.33,12.98]){
  rect(x,-7.43,x,-4.24,.256);rect(x,-2.96,x,-.56,.256);
  const leaf=x<1?.19:13.12;
  rect(leaf,-4.86,leaf,-4.24,.218);
}
rect(.33,-7.42,12.98,-7.42,.24);
for(const {x,z,width,depth} of plots)box(x,z,width,depth,.185);
box(2,-6.85,1.95,.76,.105);box(4.7,-6.96,1.25,.62);
box(12.05,-2,.71,.71);box(11.86,-2.70,.38,.38);
box(12,-5.35,.98,.98,.125);box(11.95,-6.55,.85,.62,.1);
for(const [x,z] of [[5.3,-7.07],[7.05,-7.07],[.29,-5.04],[12.55,-6.06]])box(x,z,.17,.17);
for(const [x,z] of [[.75,-6.85],[3.55,-6.94],[8.2,-6.94],[9.05,-6.94],[12.5,-.65],[17.73,-5.66],[17.73,-.99]])box(x,z,.43,.43);
for(const [x,z] of trees)box(x,z,.28,.28,.21);
for(const [x,z,r] of bushes)box(x,z,1.83*r,1.58*r,.155);
box(deckX,3.78,1.8,.56);
for(const [x,z] of [[15.1,4.83],[17.7,2.49]])box(x,z,.24,.24);
box(15.46,-5.42,.91,.91);
for(const x of [14.71,16.21])box(x,-5.42,.48,.5);
const offset=(fn,t,d)=>{
  const [x,z]=fn(t),[a,b]=fn(t-.0001),[p,q]=fn(t+.0001),yaw=Math.atan2(q-b,p-a);
  return [x-Math.sin(yaw)*d,z+Math.cos(yaw)*d];
};
for(const [t,d] of [[.21,.82],[.64,-.93]])box(...offset(shopWalk,t,d),.25,.25);
box(...offset(deliWalk,.42,-1.05),.1,.85);
// Curved flower beds are low, but never invite a walk through the blooms.
for(let i=0;i<14;i++){
  const angle=1.73+i*.225;
  box(15.46+1.56*Math.cos(angle),-5.42+1.51*Math.sin(angle),.48,.48,.14);
}
for(const side of [-1,1])for(let i=0;i<14;i++){
  const t=(i+.6)/14;
  if(side>0 && t>.365)continue;
  box(...offset(shopWalk,t,side*.9),.43,.43,.138);
}
for(const sign of [-1,1])for(let i=sign===1?3:8;i<18;i++){
  const [x,z]=offset(deliWalk,(i+.5)/20,sign*(.76+Math.sin(i*72)*.056));
  if(x>18.15&&sign<0 || x>18.6&&sign>0)continue;
  box(x,z,.33,.33,.138);
}
export function onLand([x,z],margin=.36){
  if(z< -11+margin||z>8.24-margin)return false;
  const [l,r]=coastLimits(z);
  return x>=l+margin&&x<=r-margin;
}
function crosses(a,b,r){
  let lo=0,hi=1;
  for(let k=0;k<2;k++){
    const v=b[k]-a[k];
    if(Math.abs(v)<1e-9){if(a[k]<r[k]||a[k]>r[k+2])return false;}
    else{
      const t=(r[k]-a[k])/v,u=(r[k+2]-a[k])/v;
      lo=Math.max(lo,Math.min(t,u));hi=Math.min(hi,Math.max(t,u));
      if(lo>hi)return false;
    }
  }
  return true;
}
export function dry(p){
  return onLand(p)&&!rectangles.some(([x,z,X,Z])=>p[0]>=x&&p[0]<=X&&p[1]>=z&&p[1]<=Z);
}
export function outsideLine(a,b){
  if(!onLand(a)||!onLand(b))return false;
  // The banks are piecewise linear. Check every row we cross, including inlets.
  const bottom=Math.min(a[1],b[1]),top=Math.max(a[1],b[1]);
  const l=Math.min(a[0],b[0]),r=Math.max(a[0],b[0]);
  for(const [z] of banks)if(z>bottom&&z<top &&
      !onLand([a[0]+(b[0]-a[0])*(z-a[1])/(b[1]-a[1]),z]))return false;
  for(const box of rectangles)if(box[2]>=l&&box[0]<=r&&box[1]<=top&&box[3]>=bottom&&crosses(a,b,box))return false;
  return true;
}
// Build visibility links at the accessible corners, not at regular intervals along
// the ground. Distant objects cannot cut a chord through a fence or a tree.
export function outdoorGraph(base){
  const candidates={...clearances};
  const fixed=Object.fromEntries(Object.entries(base).filter(([k,p])=>
    /^(g_|yard_|shop_|bakery_door|deli_path_)/.test(k)&&dry(p)));
  let count=0;
  for(const [x,z,X,Z] of rectangles)
    for(const p of [[x-.025,z-.025],[x-.025,Z+.025],[X+.025,z-.025],[X+.025,Z+.025]])
      if(dry(p))candidates['grass_'+(++count)]=p;
  const points={...fixed,...candidates},keys=Object.keys(points),edges=[];
  const seen=new Set();
  for(const key of keys){
    const a=points[key],directions=[];
    const near=keys.filter(k=>k!==key).map(k=>[k,Math.hypot(points[k][0]-a[0],points[k][1]-a[1])]).sort((a,b)=>a[1]-b[1]);
    for(const [k,d] of near){
      const b=points[k];
      if(d>8.5)break;
      const section=Math.floor((Math.atan2(b[1]-a[1],b[0]-a[0])+Math.PI)*6/Math.PI);
      if(directions[section]||!outsideLine(a,b))continue;
      directions[section]=true;
      const id=key<k?key+'/'+k:k+'/'+key;
      if(!seen.has(id)){edges.push([key,k]);seen.add(id);}
    }
  }
  // Only return connected corners. Isolated gaps between bushes are not destinations.
  const open=new Set(Object.keys(fixed));
  let n=0;
  while(n!==open.size){
    n=open.size;
    for(const [i,j] of edges){if(open.has(i))open.add(j);if(open.has(j))open.add(i);}
  }
  for(const k of keys)if(!open.has(k)){delete candidates[k];delete points[k];}
  return {points,nodes:candidates,edges:edges.filter(([a,b])=>open.has(a)&&open.has(b))};
}
