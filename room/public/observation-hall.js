import * as THREE from './vendor/three.module.js';
import {deckY} from './lower-layout.js';
import {encloseStair} from './stair-enclosure.js';

export function buildObservationHall(root,wood){
  const g=new THREE.Group();root.add(g);
  const color=(c)=>new THREE.MeshStandardMaterial({color:c,roughness:.62});
  const oak=color(0x916b49),walnut=color(0x664833), bronze=color(0x70614b),steel=color(0x284448);
  const walls=color(0x325359), ceiling=color(0x234047),cushion=color(0x4a847e);
  const lamp=new THREE.MeshBasicMaterial({color:0xffdb97});
  const boxGeometry=new THREE.BoxGeometry();
  function box(x,y,z,w,h,d,mat){
    const m=new THREE.Mesh(boxGeometry,mat);m.position.set(x,y,z);m.scale.set(w,h,d);g.add(m);return m;
  }
  function beam(a,b,width,mat){
    const start=new THREE.Vector3(...a),end=new THREE.Vector3(...b),v=end.sub(start);
    const m=box(...start.clone().addScaledVector(v,.5).toArray(),width,v.length(),width,mat);
    m.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),v.normalize());return m;
  }
  const x0=4.14,x1=12.55,z0=9.15,z1=14.55,top=-.52,mid=(x0+x1)/2;
  box(mid,deckY-.135,(z0+z1)/2,x1-x0,.24,z1-z0,walnut);
  const floor=new THREE.Mesh(new THREE.PlaneGeometry(x1-x0,z1-z0),
    new THREE.MeshStandardMaterial({map:wood,color:0x9d8771,roughness:.68}));
  floor.rotation.x=-Math.PI/2;floor.position.set(mid,deckY,(z0+z1)/2);g.add(floor);
  box(mid,top,(z0+z1)/2,x1-x0,.16,z1-z0,ceiling);
  box(mid,(top+deckY)/2,z0,x1-x0,top-deckY,.14,walls);
  box(x1,(top+deckY)/2,(z1+z0)/2,.14,top-deckY,z1-z0,walls);
  for(const [a,b] of [[z0,12.30],[13.53,z1]])box(x0,(top+deckY)/2,(a+b)/2,.14,top-deckY,b-a,walls);
  box(x0,-1.05,12.915,.14,1.05,1.23,walls);
  // One broad central pane, with fine joints only in the two side bays.
  const sill=deckY+.33, head=top-.19;
  box(mid,(deckY+sill)/2,z1,x1-x0,sill-deckY,.29,steel);
  box(mid,sill,z1-.05,x1-x0,.072,.37,oak);
  box(mid,head+.10,z1,x1-x0,.20,.20,steel);
  for(const y of [sill+.05,head-.01])box(mid,y,z1-.08,x1-x0,.045,.08,bronze);
  for(const x of [x0+.065,x0+.9,x1-.9,x1-.065])box(x,(head+sill)/2,z1,x===x0+.9||x===x1-.9?.036:.13,head-sill,.085,bronze);
  const pane=new THREE.MeshBasicMaterial({color:0xa5e4dd,transparent:true,opacity:.021,depthWrite:false,side:THREE.DoubleSide});
  box(mid,(head+sill)/2,z1,x1-x0,head-sill,.016,pane);
  box(mid,head+.035,z1-.125,x1-x0-.14,.027,.015,lamp);
  for(const x of [x0+.2,x1-.2])box(x,top-.11,(z0+z1)/2,.075,.028,z1-z0-.4,lamp);
  // Room bench and its timber frame.
  box(10.92,deckY+.23,11.4,1.78,.39,.57,walnut);
  box(10.92,deckY+.45,11.4,1.85,.09,.60,cushion);
  box(10.92,deckY+.70,11.07,1.85,.37,.10,cushion);
  for(let i=0;i<18;i++){
    const z=9+(i+.5)*3.82/18, y=deckY*(i+1)/18;
    box(3.62,y-.08,z,1.04,.16,3.82/18+.009,oak);
    if(i%3===0)box(3.62,y-.052,z+.108,.73,.018,.01,lamp);
  }
  box(3.62,deckY-.10,13.235,1.04,.2,.83,oak);
  for(const x of [3.08,4.16]){
    beam([x,.89,8.98],[x,deckY+.89,12.84],.048,bronze);
    for(let i=0;i<=6;i++){const f=i/6;box(x,deckY*f+.44,9+3.82*f,.04,.88,.04,steel);}
  }
  return encloseStair(g,box,beam,steel,bronze);
}
