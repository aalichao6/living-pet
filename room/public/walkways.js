// Metres in X/Z. The page and the room worker agree on the same walkable ground.
import {furniture,anchors,yard,plots,shopWalk,deli,deliWalk} from './home-layout.js';
import {outsideSpots, outdoorGraph, dry, outsideLine, onLand} from './grounds.js';
import {lowerSpots} from './lower-layout.js';

const upper = {
  foyer:[.95,yard.entry], shoe:[.85,5.4], dining_s:[2.69,5.60], dining_w:[1.05,6.15],
  dining_wm:[.93,4.2], table_end:[3.18,4], table_s:[3.19,5.88], dining_n:[1.02,3.55],
  kitchen:[2.85,1.45], k_sink:[1.3,1.45], k_fridge:[1.5,2.7], k_snack:anchors['kitchen/snack'].pos,
  living_w:[4.90,6.05], living_wm:[4.9,4.27], living_water:anchors['living/water'].pos,
  living_n:[6.30,2.86], living_e:[7.48,2.95], living_gate:[7.86,4.96],
  living_sofa:[6.3,4.37], sofa_e:[7.66,4.36], sofa_se:[7.70,6.06], living_sw:[5.05,6.7],
  living_se:[7.15,6.86], gate:[8.58,5], corridor:[9.15,5], corridor_e:[12.35,4.98],
  corridor_door:[9.15,4.76], bedroom_in:[9.15,4.03], bedroom_c:[10,3.03],
  beside:anchors['her_room/bedside'].pos, desk:[9.46,2.99], wardrobe:anchors['her_room/wardrobe'].pos,
  window_n:anchors['her_room/window'].pos, bath_out:[12.35,5.31], bath_in:[12.25,5.98],
  bath_c:[11.68,6.81], bath_vanity:anchors['bathroom/sink'].pos, bath_toilet:[11.94,6.15],
  bath_shower:anchors['bathroom/shower'].pos, laundry:anchors['laundry/washer'].pos,
  bal_door_in:[6.30,7.18], bal_door_out:[6.30,8.02], bal_c:[5.5,8.08],
  bal_w:anchors['balcony/rail'].pos, bal_e:[7.03,7.96], bal_tea:[2.26,8.06], deep_top:[3.62,8.59]
};
const lower = {
  deep_door:[4.55,13.03], deep_window:lowerSpots.observatory.window.pos, deep_bench:[10.92,12.03],
  deep_left:[9.64,10.44], deep_right:[12.13,10.44], deep_side:[12.13,12.06]
};
const bakeryNodes = {
  bakery_in:[19.18,-2.02],
  bakery_counter:anchors['bakery/counter'].pos,
  bakery_showcase:anchors['bakery/showcase'].pos,
  bakery_table:anchors['bakery/window'].pos
};
const deliNodes={
  deli_in:[20.51,deli.doorZ],deli_counter:anchors['deli/counter'].pos,
  deli_showcase:anchors['deli/showcase'].pos,deli_seat:[21.7,4.2]
};
const spur=Array.from({length:12},(_,i)=>['deli_path_'+(i+1),deliWalk((i+1)/12)]);
const mainNodes=Object.freeze({
  ...upper,...lower,...bakeryNodes,...deliNodes,...Object.fromEntries(spur),deep_landing:lowerSpots.sea_stairs.landing.pos,
  yard_door:[yard.x,yard.entry],yard_mid:[yard.x,3],yard_gate:[yard.x,yard.gate],
  g_gate:[yard.lane,yard.gate],g_front:[yard.lane,-.9],g_back:[yard.lane,-6.35],
  g_shop:[2,-6.35],g_market:[4.7,-6.35],g_compost:[11.42,-6.35],
  g_east_mid:[11.42,yard.gate],g_east_lane:[11.42,-.9],g_east_gate:[12.98,yard.gate],
  shop_start:shopWalk(0), shop_bend_a:shopWalk(.125), shop_bend_b:shopWalk(.25), shop_bend_c:shopWalk(.375),
  shop_path_1:shopWalk(.5), shop_path_2:shopWalk(.625), shop_bend_d:shopWalk(.75), shop_bend_e:shopWalk(.875), bakery_door:shopWalk(1),
  ...Object.fromEntries(plots.map(p=>['g_plot'+p.id,[p.x,p.id<4?-.9:yard.gate]]))
});
// Only the approach to a selected seat may enter its footprint.
const exterior=outdoorGraph(mainNodes);
export const NODES=Object.freeze({...mainNodes,...exterior.nodes});
const seats = [
  [outsideSpots.lookout.bench.pos,'deck_approach'],
  [outsideSpots.patio.west.pos,'tea_left'],[outsideSpots.patio.east.pos,'tea_right'],
  [anchors['deli/window'].pos,'deli_seat'],
  [anchors['living/sofa'].pos,'living_sofa'], [anchors['kitchen/dining'].pos,'dining_s'],
  [anchors['her_room/desk'].pos,'desk'], [anchors['her_room/bed'].pos,'beside'],
  [anchors['bathroom/toilet'].pos,'bath_toilet'], [anchors['balcony/chair'].pos,'bal_e'],
  [lowerSpots.observatory.bench.pos,'deep_bench']
];
const lanes=[
  ['shop_path_2',...spur.map(([k])=>k),'deli_in'],
  ['foyer','yard_door','yard_mid','yard_gate','g_gate'],
  ['g_front','g_gate','g_back','g_shop','g_market','g_compost'],
  ['g_front','g_plot0','g_plot1','g_plot2','g_plot3','g_east_lane'],
  ['g_gate','g_plot4','g_plot5','g_plot6','g_plot7','g_east_mid','g_east_gate','shop_start','shop_bend_a','shop_bend_b','shop_bend_c','shop_path_1','shop_path_2','shop_bend_d','shop_bend_e','bakery_door','bakery_in'],
  ['g_compost','g_east_mid','g_east_lane'],
  ['deep_top','deep_landing','deep_door']
].flatMap(row=>row.slice(1).map((b,i)=>[row[i],b]));
export const walls=[
  [deli.x0,deli.z0,deli.x0,deli.doorZ-deli.doorWidth/2],
  [deli.x0,deli.doorZ+deli.doorWidth/2,deli.x0,deli.z1],
  [deli.x1,deli.z0,deli.x1,deli.z1],
  [deli.x0,deli.z0,deli.x1,deli.z0],[deli.x0,deli.z1,deli.x1,deli.z1],
  [8.4,0,8.4,4.4],[8.4,5.6,8.4,7.6],[8.4,4.4,8.7,4.4],[9.6,4.4,13.2,4.4],
  [10.8,5.6,10.8,8.2],[10.8,5.6,11.9,5.6],[12.8,5.6,13.2,5.6],
  [0,7.6,5.72,7.6],[6.88,7.6,10.8,7.6],[8.2,7.6,8.2,9],
  [8.2,7.6,10.8,9],[10.8,8.2,13.2,9],
  [18.2,-6.0,18.2,-2.60],[18.2,-1.45,18.2,-0.8],
  [22.0,-6.0,22.0,-0.8],[18.2,-6.0,22.0,-6.0],[18.2,-0.8,22.0,-0.8]
];
function expand([x,z,X,Z],r){return [x-r,z-r,X+r,Z+r];}
export const solids=Object.values(furniture).map(([x,z,w,d])=>expand([x-w/2,z-d/2,x+w/2,z+d/2],.18))
  .concat(walls.map(r=>expand(r,.26)));
const inside=([x,z],[a,b,c,d])=>x>=a&&x<=c&&z>=b&&z<=d;
const zone=p=>inside(p,[.26,.26,12.94,8.74])?upper:inside(p,[4.4,9.41,12.29,14.1])?lower:inside(p,[18.46,-5.74,21.74,-1.06])?bakeryNodes:inside(p,[deli.x0+.26,deli.z0+.26,deli.x1-.26,deli.z1-.26])?deliNodes:null;
const stairway=p=>inside(p,[3.32,8.76,3.92,13.39]);
const distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
function crosses(a,b,r){
  let lo=0,hi=1;
  for(let i=0;i<2;i++){
    const delta=b[i]-a[i];
    if(Math.abs(delta)<1e-10){
      if(a[i]<r[i]||a[i]>r[i+2])return false;
    }else{
      const t=(r[i]-a[i])/delta,u=(r[i+2]-a[i])/delta;
      lo=Math.max(lo,Math.min(t,u));hi=Math.min(hi,Math.max(t,u));
      if(lo>hi)return false;
    }
  }
  return true;
}
const clear=(a,b)=>!solids.some(rect=>crosses(a,b,rect));
function projection(p,a,b){
  const x=b[0]-a[0],z=b[1]-a[1];
  const t=Math.max(0,Math.min(1,((p[0]-a[0])*x+(p[1]-a[1])*z)/(x*x+z*z)));
  return [a[0]+t*x,a[1]+t*z];
}
const onLine=(p,a,b)=>distance(p,projection(p,a,b))<1e-6;
function roomEdges(nodes){
  const edges=[],keys=Object.keys(nodes);
  for(const [i,k] of keys.entries())for(const j of keys.slice(0,i)){
    if(clear(nodes[k],nodes[j]))edges.push([k,j]);
  }
  return edges;
}
export const EDGES=Object.freeze([...lanes,...exterior.edges,...roomEdges(upper),...roomEdges(lower),...roomEdges(bakeryNodes),...roomEdges(deliNodes)]);
// Free points connect only to visible stations, or to both ends of their
// current path segment. This works when an action changes half way down a stair.
export function neighbors(p){
  const exact=Object.keys(NODES).find(k=>distance(p,NODES[k])<1e-7);
  if(exact)return [exact];
  for(const [seat,k] of seats)if(onLine(p,seat,NODES[k]))return [k];
  if(stairway(p))return ['deep_top','deep_landing'];
  const area=zone(p);
  if(area&&clear(p,p))return Object.keys(area).filter(k=>clear(p,area[k]));
  const lane=lanes.find(([a,b])=>onLine(p,NODES[a],NODES[b]));
  if(lane)return lane;
  if(dry(p)){
    const outer=Object.keys(exterior.points).filter(k=>outsideLine(p,NODES[k]));
    if(outer.length)return outer;
  }
  return [];
}
export function straight(a,b){
  const room=zone(a);
  return (stairway(a)&&stairway(b))||(room&&zone(b)===room&&clear(a,b))||(!room && !zone(b) && outsideLine(a,b))||
    lanes.some(([i,j])=>onLine(a,NODES[i],NODES[j])&&onLine(b,NODES[i],NODES[j]));
}
function closest(p,options){
  let best=null,d=Infinity;
  for(const q of options){const l=distance(q,p);if(l<d){d=l;best=q;}}
  return best?.slice()||null;
}
// A free step must be on the navigable side of a doorway, including a stop
// midway through a seat approach. Only a deliberate seat action enters a seat.
export function transitPoint(p){
  return !!p && p.length===2&&p.every(Number.isFinite)&&(
    lanes.some(([a,b])=>onLine(p,NODES[a],NODES[b]))||
    seats.some(([seat,k])=>onLine(p,seat,NODES[k])));
}
export function freeGround(p){
  if(!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite))return false;
  if(stairway(p))return true;
  const a=zone(p);
  if(a)return clear(p,p)&&Object.values(a).some(q=>clear(p,q));
  if(lanes.some(([i,j])=>onLine(p,NODES[i],NODES[j])))return true;
  return dry(p)&&Object.values(exterior.points).some(q=>outsideLine(p,q));
}
export function safePoint(p,rooms){
  if(!Array.isArray(p)||!p.every(Number.isFinite)||p.length!==2)return null;
  const room=rooms.find(r=>inside(p,r.bounds));
  if(!room)return null;
  if(freeGround(p))return p.slice();
  if(room.id==='sea_stairs'||(room.id==='balcony'&&p[0]>3.08&&p[0]<4.16&&p[1]>8.74)){
    if(p[0]>=3.08&&p[0]<=4.14)return [Math.max(3.32,Math.min(3.92,p[0])),Math.max(8.78,Math.min(13.39,p[1]))];
    return closest(p,lanes.filter(([a])=>a.startsWith('deep_'))
      .map(([a,b])=>projection(p,NODES[a],NODES[b])));
  }
  if(['garden','yard','bakery_path','deli_path','east','west','north','patio','lookout'].includes(room.id)){
    if(!onLand(p,0))return null;
    for(let ring=1;ring<=17;ring++){
      for(let i=0;i<32;i++){
        const t=i*Math.PI/16,q=[p[0]+ring*.085*Math.cos(t),p[1]+ring*.085*Math.sin(t)];
        if(dry(q)&&freeGround(q))return q;
      }
    }
    return null;
  }
  const area=room.id==='observatory'?lower:room.id==='bakery'?bakeryNodes:room.id==='deli'?deliNodes:upper;
  const valid=q=>zone(q)===area&&inside(q,room.bounds)&&!solids.some(r=>inside(q,r))&&
    Object.values(area).some(a=>clear(q,a));
  if(valid(p))return p.slice();
  const candidates=Object.values(area).filter(q=>inside(q,room.bounds));
  for(let i=1;i<=18;i++){
    const ring=[];
    for(let j=0;j<24;j++){
      const a=j*Math.PI/12,q=[p[0]+.08*i*Math.cos(a),p[1]+.08*i*Math.sin(a)];
      if(valid(q))ring.push(q);
    }
    if(ring.length)return closest(p,ring);
  }
  return closest(p,candidates);
}