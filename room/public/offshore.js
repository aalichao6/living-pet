import * as THREE from './vendor/three.module.js';

// All solid details on a vessel (or island group) share one draw call.
const haze = new THREE.Color(0x96b3bb);
const sunlight = new THREE.Vector3(-.42,.82,-.39).normalize();
const pebble = new THREE.IcosahedronGeometry(1,1).getAttribute('position');

function geometryBuilder(atmosphere) {
  const positions=[], colors=[];
  const a=new THREE.Vector3(), b=new THREE.Vector3(), tint=new THREE.Color();
  function face(p,q,r,color) {
    a.set(q[0]-p[0],q[1]-p[1],q[2]-p[2]);
    b.set(r[0]-p[0],r[1]-p[1],r[2]-p[2]);
    const light=.76+.24*Math.max(0,a.cross(b).normalize().dot(sunlight));
    tint.set(color).multiplyScalar(light).lerp(haze,atmosphere);
    // The physical wave mesh ends before this distant scenery. Clip the
    // submerged profile at its waterline instead of showing a rock's underside.
    for(const pt of [p,q,r])positions.push(pt[0],Math.max(0,pt[1]),pt[2]);
    for(let i=0;i<3;i++)colors.push(tint.r,tint.g,tint.b);
  }
  function loft(bottom,top,wall,roof) {
    const center=top.reduce((s,v)=>s.map((n,k)=>n+v[k]/top.length),[0,0,0]);
    for(let i=0;i<top.length;i++) {
      const j=(i+1)%top.length;
      face(bottom[i],top[i],bottom[j],wall);
      face(bottom[j],top[i],top[j],wall);
      face(center,top[j],top[i],roof);
    }
  }
  function box(x,y,z,w,h,d,color) {
    const ring=dy=>[[-1,-1],[1,-1],[1,1],[-1,1]].map(([i,j])=>[x+i*w/2,dy,z+j*d/2]);
    loft(ring(y),ring(y+h),color,color);
  }
  function oval(x,y,z,w,h,d,angle,color) {
    const cos=Math.cos(angle), sin=Math.sin(angle);
    for(let i=0;i<pebble.count;i+=3){
      const points=[i,i+1,i+2].map(j=>{
        const px=pebble.getX(j)*w, pz=pebble.getZ(j)*d;
        return [x+cos*px-sin*pz,y+pebble.getY(j)*h,z+sin*px+cos*pz];
      });
      face(...points,color);
    }
  }
  function finish(material) {
    const geo=new THREE.BufferGeometry();
    geo.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));
    geo.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
    geo.computeBoundingSphere();
    return new THREE.Mesh(geo,material);
  }
  return {face,loft,box,oval,finish};
}

function sternWash(daylight) {
  const positions=[], colors=[];
  const steps=24;
  for(const side of [-1,1]){
    function cross(j){
      const t=j/steps;
      const x=-10.9-14*t;
      const center=side*(.67+4.6*t+.16*Math.sin(17*t));
      return [x,center,.29+.54*t,.28*(1-t)**1.45*(.68+.32*Math.cos(22*t))];
    }
    for(let i=0;i<steps;i++){
      const a=cross(i), b=cross(i+1);
      for(const lane of [-1,1]){
        for(const [station,offset] of [[a,0],[a,lane],[b,lane],[a,0],[b,lane],[b,0]]){
          positions.push(station[0],.025,station[1]+station[2]*offset);
          colors.push(.57,.75,.76,offset===0?station[3]:0);
        }
      }
    }
  }
  const geo=new THREE.BufferGeometry();
  geo.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));
  geo.setAttribute('color',new THREE.Float32BufferAttribute(colors,4));
  const mat=new THREE.MeshBasicMaterial({vertexColors:true,fog:false,toneMapped:false,
    transparent:true,depthWrite:false,side:THREE.DoubleSide});
  mat.color=daylight;
  const wake=new THREE.Mesh(geo,mat);
  wake.renderOrder=-2;
  return wake;
}

// Bow at +X. Successively shorter promenade decks, panoramic bridge glazing,
// davit-hung tenders and the funnel remain legible even from the garden.
function liner(material,classic) {
  const g=geometryBuilder(classic ? .105 : .16);
  const white=0xf0e9db, glass=0x315468, hull=classic?0x294459:0xdae3de;
  const plan=[[-.5,-.32],[-.45,-.5],[.29,-.5],[.425,-.35],[.485,-.13],
    [.50,0],[.485,.13],[.425,.35],[.29,.5],[-.45,.5],[-.5,.32]];
  const ring=(x,y,length,width)=>plan.map(([i,j])=>[x+i*length,y,j*width]);
  function deck(x,y,length,width,height,side,top=white) {
    g.loft(ring(x,y,length,width),ring(x,y+height,length,width),side,top);
  }
  g.loft(ring(-.28,-.10,22.8,2.65),ring(0,1.02,24.4,3.85),hull,white);
  deck(0,1.02,24.4,3.85,.11,white);
  deck(-.6,1.13,21.6,3.57,.19,glass);
  const levels=classic?4:3;
  for(let i=0;i<levels;i++) {
    const x=-.35+i*.22, y=1.32+i*.48, len=20.2-i*1.47, w=3.57-i*.16;
    deck(x,y,len,w,.22,white);
    deck(x,y+.22,len-.10,w-.07,.22,glass);
    deck(x,y+.44,len+.07,w+.09,.04,white);
    for(let port=-1;port<=1;port+=2){
      for(let j=-.40*len;j<.27*len;j+=.90)g.box(x+j,y+.21,port*(w-.07)/2,.10,.23,.025,white);
    }
  }
  for(const z of [-1.78,1.78])for(const x of [-7.8,-5.9,-4.0,-2.1]){
    g.oval(x,1.55,z,.70,.18,.20,0,0xd77d39);
  }
  const roof=1.32+levels*.48;
  deck(4.0,roof,4.8,2.93,.33,glass);
  deck(4.0,roof+.33,4.9,3.0,.095,white);
  const funnel=(x,base,color)=>{
    g.loft(ring(x,roof,1.9,1.20),ring(x-.35,roof+base,1.60,1.04),color,color);
    deck(x-.35,roof+base,1.62,1.05,.22,0x36434b);
  };
  funnel(-3.4,classic?1.13:.90,classic?0xdb9755:0x4c8c9a);
  if(classic)funnel(-6.0,.88,0xdb9755);
  g.box(6.1,roof+.40,0,.072,1.0,.072,0x65727a);
  g.box(6.1,roof+1.13,0,.7,.045,.045,white);
  g.oval(.8,roof+.27,.56,.25,.27,.25,0,white);
  return g.finish(material);
}

function islets(material) {
  const g=geometryBuilder(.24);
  let seed=27731;
  function random() {seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;}
  function island(cx,cz,rx,rz,height,phase) {
    const segments=54,rings=12;
    function point(radius,angle) {
      const x=radius*Math.cos(angle), z=radius*Math.sin(angle);
      const shore=1+.11*Math.sin(3*angle+phase)+.065*Math.cos(7*angle-phase)+.031*Math.sin(13*angle);
      const ridge=.33+.68*Math.exp(-6*(x+.24)**2-1.7*(z-.20)**2)
        +.38*Math.exp(-24*(x-.48)**2-2*z*z);
      const rough=.045*Math.sin(16*x+5*z+phase)*Math.cos(8*z-4*x);
      const y=height*Math.pow(Math.max(0,1-radius*radius),1.32)*(ridge+rough)-.27;
      return [cx+rx*x*shore,y,cz+rz*z*shore];
    }
    let previous;
    for(let row=0;row<=rings;row++) {
      const edge=[];
      for(let i=0;i<segments;i++)edge.push(point(row/rings,i*2*Math.PI/segments));
      if(previous)for(let i=0;i<segments;i++) {
        const j=(i+1)%segments;
        const col=row>rings-1?0xbdac8d:row>rings-3?0x8d9382:0x5c7969;
        g.face(previous[i],edge[j],edge[i],col);
        if(row>1)g.face(previous[i],previous[j],edge[j],col);
      }
      previous=edge;
    }
    // Low wind-shaped vegetation breaks the ridge. Granite outcrops follow
    // the waterline, so at a distance the islands read as separate skerries.
    for(let i=0;i<58;i++){
      const [x,y,z]=point(.81*Math.sqrt(random()),random()*2*Math.PI);
      const size=(.038+random()*.033)*rx;
      g.oval(x,y,z,size,.5*size,size*.68,random()*3,i%3?0x4d7165:0x66846a);
    }
    for(let i=0;i<14;i++){
      const [x,,z]=point(.92+random()*.23,random()*2*Math.PI);
      const size=rx*(.045+.085*random());
      g.oval(x,.04,z,size,size*.39,size*.65,random()*3,i%2?0x808785:0x979789);
    }
  }
  island(99,316,17.2,9.2,7.9,.4);
  island(80,298,6.5,3.4,2.4,1.9);
  island(-87,332,14.4,7.0,4.9,2.8);
  for(const [x,z,w,h,d] of [[-66,322,4.2,1.35,2.4],[-62,323,1.5,.64,1.1],
    [-104,337,3.6,1.2,2],[71,294,2.7,.82,1.1],[113,308,3.1,1.0,1.6]]){
    g.oval(x,.03,z,w,h,d,.62*x,0x858e90);
  }
  return g.finish(material);
}

export function buildOffshore(parent,daylight) {
  const group=new THREE.Group();
  group.name='Offshore islands and cruise ships';
  parent.add(group);
  const material=new THREE.MeshBasicMaterial({vertexColors:true,fog:false,toneMapped:false});
  material.color=daylight;
  group.add(islets(material));
  const flagship=liner(material,true), traveller=liner(material,false);
  flagship.position.set(31,0,192);
  flagship.rotation.y=.16;
  traveller.scale.setScalar(.84);
  traveller.add(sternWash(daylight));
  group.add(flagship,traveller);
  return (seconds,aboveWater)=>{
    group.visible=aboveWater;
    if(!aboveWater)return;
    const phase=(seconds%1200)*2*Math.PI/1200;
    traveller.position.set(-28+15*Math.sin(phase),.045*Math.sin(seconds*.74),240+4.6*Math.cos(phase));
    traveller.rotation.y=Math.atan2(4.6*Math.sin(phase),15*Math.cos(phase));
    flagship.position.y=.047*Math.sin(seconds*.62);
  };
}
