import * as THREE from './vendor/three.module.js';
import {bakery as B,shopWalk} from './home-layout.js';
import {craft,coastalRoof} from './coastal-craft.js';
import {serving,boardDefaults} from './bakery-goods.js';

const PI=Math.PI, milk=0xfff2d8, pine=0x194749, teal=0x20746d, sea=0x459389, sky=0x82b8a2;
const coral=0xe45340, peach=0xffb677, gold=0xe7a755, walnut=0x713e2c, oak=0xb47141;
function paint(parent,w,h,x,y,z,ry,W,H,draw,opts={}){
  const canvas=document.createElement('canvas');canvas.width=W;canvas.height=H;
  const ctx=canvas.getContext('2d');draw?.(ctx,W,H);
  const map=new THREE.CanvasTexture(canvas);map.anisotropy=4;map.colorSpace=THREE.SRGBColorSpace;
  const plane=new THREE.Mesh(new THREE.PlaneGeometry(w,h),new THREE.MeshStandardMaterial({map,roughness:.73,emissive:0xffdeb2,emissiveMap:map,emissiveIntensity:H===1024?0:.21,...opts}));
  plane.position.set(x,y,z);plane.rotation.y=ry;parent.add(plane);
  return {ctx,map,plane};
}
function logotype(c,w,h) {
  c.fillStyle='#123d41';c.fillRect(0,0,w,h);
  c.strokeStyle='#f3bd72';c.lineWidth=6;c.strokeRect(14,14,w-28,h-28);
  c.fillStyle='#fff1c9';c.textAlign='center';c.textBaseline='middle';
  c.font='bold 140px "Microsoft YaHei",sans-serif';c.fillText('海 风 甜 品 店',w/2,h*.53,w*.81);
  for(const x of [w*.064,w*.936]){
    c.save();c.translate(x,h/2);c.rotate(PI/4);c.fillStyle='#eeb967';c.fillRect(-13,-13,26,26);c.restore();
  }
}
function shell(parent,lit){
  const c=craft(parent,'sea-glass-storefront'), {box,cyl,oval,rod,ring,panel}=c;
  const glass=new THREE.MeshPhysicalMaterial({color:0xb4f4f0,roughness:.1,opacity:.15,transparent:true,depthWrite:false,side:THREE.DoubleSide});
  function pane(x,y,z,w,h,ry=0){
    const m=new THREE.Mesh(new THREE.PlaneGeometry(w,h),glass);m.position.set(x,y,z);m.rotation.y=ry;parent.add(m);
  }
  function light(x,y,z,r,sy=1) {
    const m=new THREE.Mesh(new THREE.SphereGeometry(r,16,10),lit);m.position.set(x,y,z);m.scale.y=sy;parent.add(m);
  }
  const cx=20.1,cz=-3.4;
  box(0xb9a282,cx,-.049,cz,4.24,.16,5.64);
  const tile=paint(parent,3.79,5.18,cx,.034,cz,0,768,1024,(ctx,w,h)=>{
    ctx.fillStyle='#dbbf92';ctx.fillRect(0,0,w,h);
    for(let x=0;x<=w;x+=64)for(let y=0;y<=h;y+=64){
      ctx.fillStyle=(x+y)%128?'#fff4db':'#f5e4c7';ctx.fillRect(x+1,y+1,62,62);
      ctx.save();ctx.translate(x,y);ctx.rotate(PI/4);ctx.fillStyle='#44877e';ctx.fillRect(-7,-7,14,14);ctx.restore();
    }
  });
  tile.plane.rotation.x=-PI/2;tile.plane.receiveShadow=true;
  // Local façade coordinates specify horizontal position, then height and outward projection.
  function elevation(x,z,angle,span,openings,front=false) {
    const sin=Math.sin(angle),cos=Math.cos(angle);
    function part(col,a,y,d,w,h,t){box(col,x+a*cos+d*sin,y,z-a*sin+d*cos,w,h,t,[0,angle,0]);}
    let u=-span/2;
    function wall(a,b,sill,h){
      if(b<=a||h<=sill)return;
      part(milk,(a+b)/2,(sill+h)/2,0,b-a,h-sill,.16);
      if(!sill) {
        part(teal,(a+b)/2,.337,.094,b-a,.67,.045);
        part(pine,(a+b)/2,.106,.114,b-a,.19,.057);
        part(sea,(a+b)/2,.669,.122,b-a,.052,.078);
        for(let i=a+.093;i<b-.02;i+=.142)part(sea,i,.409,.121,.017,.416,.014);
      }
    }
    for(const [a,b,sill,head,count] of openings) {
      wall(u,a,0,B.h);wall(a,b,0,sill);wall(a,b,head,B.h);u=b;
      for(const side of [a,b])part(pine,side,(head+sill)/2,.01,.085,head-sill+.09,.247);
      part(teal,(a+b)/2,head,.014,b-a+.135,.107,.23);
      if(!sill)continue;
      part(oak,(a+b)/2,sill,.025,b-a+.24,.095,.296);
      part(pine,(a+b)/2,head-.285,.01,b-a,.038,.107);
      for(let j=1;j<count;j++)part(teal,a+(b-a)*j/count,(head+sill)/2,0,.047,head-sill,.138);
      for(let j=0;j<count;j++)part(teal,a+(b-a)*(j+.5)/count,head-.14,0,.028,.263,.084);
      pane(x+cos*(a+b)/2,(head+sill)/2,z-sin*(a+b)/2,b-a,head-sill,angle);
    }
    wall(u,span/2,0,B.h);
    for(const a of [-span/2+.05,span/2-.05]){
      part(teal,a,1.368,.094,.174,2.736,.11);
      part(pine,a,.218,.116,.20,.426,.123);
      part(pine,a,2.483,.106,.246,.32,.126);
      for(const y of [.425,2.345,2.598])part(gold,a,y,.125,.217,.042,.127);
    }
    part(teal,0,2.51,.103,span,.382,.092);
    part(pine,0,2.687,.132,span+.08,.096,.136);
    part(gold,0,2.325,.127,span,.026,.11);
    if(!front)for(let i=-span/2+.25;i<span/2-.1;i+=.144)part(sea,i,2.5,.157,.042,.24,.029);
  }
  elevation(B.x0,cz,-PI/2,5.2,[[-2.17,.29,.736,2.205,3],[.805,1.955,0,2.15,0]],true);
  elevation(B.x1,cz,PI/2,5.2,[[-1.51,1.51,.906,2.205,3]]);
  elevation(cx,B.z1,0,3.8,[[-1.17,1.17,.797,2.205,3]]);
  elevation(cx,B.z0,PI,3.8,[]);
  box(pine,20.10,2.654,-5.872,3.67,.143,.122);
  // Door opens along the wall, with the threshold at the path centre.
  box(oak,18.2,.032,B.doorZ,.26,.042,1.15);
  box(0x9d4832,17.758,.055,B.doorZ,.509,.018,.944);
  for(let j=0;j<6;j++)box(0xe4a56e,17.57+j*.074,.065,B.doorZ,.018,.003,.885);
  for(const x of [18.35,19.25])box(teal,x,1.085,-1.418,.084,2.09,.077);
  for(const y of [.156,.549,2.057])box(teal,18.8,y,-1.418,.95,.149,.08);
  box(sea,18.8,.33,-1.418,.86,.37,.064);pane(18.8,1.31,-1.418,.841,1.39);
  box(gold,19.23,1.044,-1.478,.045,.25,.064);
  for(const z of [-2.844,-1.096]){
    box(pine,18.075,1.85,z,.13,.224,.102);
    rod(walnut,[18,1.935,z],[17.838,1.935,z],.02);
    cyl(walnut,17.847,1.9,z,.054,.134,.085);light(17.847,1.779,z,.082,1.22);
    cyl(gold,17.847,1.678,z,.056,.037,.047);
  }
  // Curved striped canvas. Each scallop follows its own stripe, including the canopy top.
  const N=13, step=2.73/N;
  for(let j=0;j<N;j++){
    const col=j%2?0xfff2d6:coral;
    const z=-4.34+(j-(N-1)/2)*step;
    const a=[[18.071,2.288],[17.85,2.264],[17.608,2.19],[17.417,2.061],[17.267,1.853]];
    for(let k=1;k<a.length;k++){
      const [x0,y0]=a[k-1],[x1,y1]=a[k];
      box(col,(x0+x1)/2,(y0+y1)/2,z,Math.hypot(x1-x0,y1-y0)+.008,.027,step,[0,0,Math.atan2(y0-y1,x0-x1)]);
    }
    box(col,17.266,1.794,z,.029,.129,step);
    cyl(col,17.266,1.732,z,step*.5,step*.5,.03,[0,0,PI/2],24);
  }
  for(const z of [-5.65,-3.03])rod(gold,[18.09,1.501,z],[17.282,1.864,z],.015);
  box(0x9c592b,18.018,2.497,-3.4,.087,.471,3.23);
  paint(parent,3.15,.41,17.97,2.497,-3.4,-PI/2,1536,240,logotype);
  // Flower boxes below the display and sun-facing window.
  for(const south of [false,true]){
    const x=south?20.1:17.92,z=south?-.524:-4.34;
    box(pine,x,.557,z,south?2.55:.303,.214,south?.303:2.55);
    box(oak,x,.658,z,south?2.59:.321,.067,south?.321:2.59);
    for(let i=0;i<17;i++){
      const xx=x+(south?(i-8)*.144:0),zz=z+(!south?(i-8)*.144:0);
      for(let k=0;k<3;k++){
        const a=k*2.1+i;
        c.leaf(k%2?0x6f9841:0x407548,xx+.077*Math.cos(a),.712+.035*Math.sin(i),zz+.077*Math.sin(a),.121,.096,.125);
      }
      for(let k=0;k<5;k++)c.leaf([0xff889b,0xffd25c,0xffeeee][i%3],xx+.038*Math.cos(k*1.257),.793+.041*Math.sin(i),zz+.038*Math.sin(k*1.257),.044,.039,.044);
      c.leaf(gold,xx,.823+.042*Math.sin(i),zz,.028,.038,.028);
    }
  }
  // Side sign and a cake silhouette, facing arrivals from the house.
  rod(pine,[18.09,2.43,-.975],[17.25,2.43,-.975],.029);
  rod(pine,[18.09,2.12,-.975],[17.68,2.43,-.975],.019);
  for(const x of [17.32,17.63])rod(gold,[x,2.43,-.975],[x,2.236,-.975],.009);
  cyl(teal,17.475,2.049,-.975,.284,.284,.072,[PI/2,0,0],36);
  for(const s of [-1,1]){
    const z=-.975+s*.043;
    ring(gold,17.475,2.049,z,.253,.014);
    box(milk,17.475,1.99,z,.267,.135,.025);
    box(coral,17.475,1.992,z+s*.015,.267,.03,.012);
    oval(rose,17.475,2.134,z,.051,.061,.042);
    oval(sky,17.524,2.19,z,.05,.016,.025,[0,0,.53]);
  }
  c.bake().castShadow=true;
}
const rose=0xee5266;
function decoratePeak(roof,world) {
  const c=craft(roof,'bakery-roundel');
  c.cyl(pine,-2.053,.627,0,.43,.43,.104,[0,0,PI/2],40);
  c.ring(gold,-2.114,.627,0,.40,.033,[0,PI/2,0]);
  c.ring(milk,-2.112,.627,0,.342,.012,[0,PI/2,0]);
  c.oval(0x86d4c6,-2.121,.601,-.045,.026,.128,.193);
  c.oval(milk,-2.127,.546,-.046,.024,.074,.158);
  c.oval(0x173333,-2.151,.626,-.141,.008,.02,.02);
  for(const s of [-1,1]){
    c.oval(sea,-2.118,.674+s*.05,.181,.02,.043,.101,[s*.66,0,0]);
    c.oval(milk,-2.119,.812,-.067+s*.044,.014,.046,.018,[s*.73,0,0]);
    c.oval(gold,-2.14,.54,s*1.01,.023,.057,.057);
    for(let j=0;j<3;j++)c.box(teal,-2.104,.415+j*.118,s*(.962-.077*j),.047,.053,.644-j*.097);
  }
  world.roofFrameMats.push(c.bake().material);
}


// The worker and rendered paving follow the same curve, including the gate and threshold.
function promenade(group,lit) {
  const path=new THREE.Group();path.name='bakery-walkway';group.add(path);
  const c=craft(path,'sandstone-and-terrace',{side:THREE.DoubleSide}),plants=craft(path,'seaside-garden');
  const {box,rod,oval,cyl,ring,panel}=c;
  const PI=Math.PI, tau=PI*2,walk=shopWalk;
  let seed=246;const rand=()=>((seed=Math.imul(1664525,seed)+1013904223>>>0)/4294967296);
  const point=(t,d)=>{
    const [x,z]=walk(t), [x1,z1]=walk(t+.0001),[x0,z0]=walk(t-.0001);
    const a=Math.atan2(z1-z0,x1-x0);return [x-Math.sin(a)*d,z+Math.cos(a)*d];
  };
  function stone(t,u,l,r,col,y) {
    const coords=[point(t,l),point((t+u)/2,l),point(u,l),point(u,r),point((t+u)/2,r),point(t,r)];
    panel(col,coords.map(([x,z])=>[x,-z]),y+.065,0,-.065,0,[-PI/2,0,0]);
  }
  const pavers=[0xedd4ac,0xf0dbba,0xe2c7a3,0xf4dfbe,0xdec49f];
  for(let j=0;j<14;j++){
    const a=j/14,b=(j+1)/14;
    stone(a,b,-.564,.564,0xa38b72,.022);
    for(const s of [-1,1])stone(a+.001,b-.001,s*.457,s*.557,j%2?0xb27a60:0xc68b69,.055);
    const middle=(j%2?.126:-.126)+rand()*.06;
    for(const [l,r] of [[-.443,middle-.009],[middle+.009,.443]])stone(a+.0016,b-.0016,l,r,pavers[Math.floor(rand()*pavers.length)],.045);
  }
  // A flush rectangular landing; no overlapping corner slabs.
  box(0xb27a60,17.675,-.011,B.doorZ,.69,.106,1.54);
  for(const s of [-1,1])box(0xf0d7ae,17.676,.035,B.doorZ+s*.335,.673,.025,.65);
  const lights=[];
  for(const [t,d] of [[.21,.82],[.64,-.93]]){
    const [x,z]=point(t,d);
    cyl(0x21444a,x,.053,z,.09,.13,.147);
    cyl(0x275354,x,.345,z,.047,.063,.54);
    cyl(0xba7740,x,.6,z,.113,.075,.075);
    const bulb=new THREE.Mesh(new THREE.CylinderGeometry(.091,.072,.204,8),lit);
    bulb.position.set(x,.737,z);path.add(bulb);
    for(const dx of [-.06,.06])for(const dz of [-.06,.06])rod(0x284b49,[x+dx,.617,z+dz],[x+dx,.85,z+dz],.009);
    cyl(0x23484b,x,.877,z,.041,.15,.105,null,8);
    oval(0xe5aa58,x,.95,z,.026,.048,.026);
    const pt=new THREE.PointLight(0xffce82,1,4,2);pt.position.set(x,.748,z);path.add(pt);lights.push(pt);
  }
  function bloom(x,y,z,s,color){
    plants.leaf(rand()<.5?0x366d50:0x628745,x,y+.34*s,z,s,.76*s,.95*s,[.1,rand()*6,.1]);
    for(let i=0;i<6;i++){
      const a=i*2.4,r=.56*s;
      const px=x+r*Math.sin(a),pz=z+r*Math.cos(a),py=y+s*(.81+rand()*.28);
      plants.leaf(0x86ad54,px,py-.12*s,pz,.47*s,.18*s,.16*s,[0,-a,rand()-.5]);
      for(let j=0;j<5;j++)plants.leaf(color,px+Math.sin(j*tau/5)*s*.135,py,pz+Math.cos(j*tau/5)*s*.135,.13*s,.1*s,.13*s);
      plants.leaf(0xffbd44,px,py+.049*s,pz,.09*s,.09*s,.09*s);
    }
  }
  const hues=[0xfff5ce,0xef7b91,0xb6a5ec,0xffab6c,0xf8d8dc];
  for(const d of [-1,1])for(let i=0;i<14;i++){
    const t=(i+.6)/14;
    if(d>0&&t>.365)continue;
    const [x,z]=point(t,d*(.81+rand()*.19));
    if(Math.hypot(x-lights[0].position.x,z-lights[0].position.z)<.24||Math.hypot(x-lights[1].position.x,z-lights[1].position.z)<.24)continue;
    bloom(x,-.04,z,.16+rand()*.11,hues[Math.floor(i/3+(d===1?1:0))%5]);
  }
  // Curved bistro chairs and parasol sit to the left of the path, clear of the door.
  const X=15.46,Z=-5.42;
  cyl(0xc3a17a,X,-.022,Z,1.38,1.40,.063,null,48);
  cyl(0xefdbb8,X,.008,Z,1.32,1.32,.017,null,48);
  ring(0xae7051,X,.018,Z,1.227,.014,[PI/2,0,0]);
  for(const side of [-1,1]){
    const cx=X+side*.75,cz=Z;
    for(const a of [-1,1])for(const b of [-1,1])rod(0x7e5036,[cx+.189*a,.02,cz+.189*b],[cx+.135*a,.45,cz+.135*b],.024);
    cyl(0xa77744,cx,.445,cz,.25,.25,.052);
    cyl(0x208782,cx,.491,cz,.231,.227,.055);
    let prev;
    for(let j=-4;j<=4;j++){
      const x=cx+side*.226*Math.cos(j*.31),z=cz+.225*Math.sin(j*.31),pt=[x,.88-j*j*.004,z];
      rod(0xb77744,[x,.453,z],pt,.016);
      if(prev)rod(0x84562e,prev,pt,.03);prev=pt;
    }
  }
  cyl(0x26494a,X,.049,Z,.156,.22,.066);
  cyl(0x28545a,X,.405,Z,.049,.062,.70);
  cyl(0x995737,X,.76,Z,.427,.417,.06,null,40);cyl(0xffeaca,X,.797,Z,.41,.41,.016,null,40);
  cyl(0xb27c48,X,1.66,Z,.025,.027,1.78);
  const pastry=serving('croissant',1.52);pastry.position.set(X+.19,.811,Z+.08);path.add(pastry);
  cyl(0xfff2df,X-.18,.88,Z-.03,.078,.053,.15);cyl(0x884932,X-.18,.954,Z-.03,.066,.066,.006);
  ring(0xfff2df,X-.18,.89,Z-.112,.046,.009,[0,PI/2,0]);
  for(let i=0;i<12;i++){
    const rot=[0,i*PI/6,0];
    c.form(new THREE.CylinderGeometry(.075,1.05,.38,4,1,true,0,PI/6),i%2?0xfff3d5:0x258980,X,2.355,Z,1,1,1,rot);
    c.form(new THREE.CylinderGeometry(1.05,1.05,.09,4,1,true,0,PI/6),i%2?0xffe6b8:0x196961,X,2.12,Z,1,1,1,rot);
    rod(0x985a32,[X,2.51,Z],[X+1.04*Math.sin(i*PI/6),2.16,Z+1.04*Math.cos(i*PI/6)],.012);
  }
  oval(0xd89346,X,2.568,Z,.08,.087,.08);
  for(let j=0;j<14;j++){
    const a=1.73+j*.225;
    bloom(X+1.56*Math.cos(a),-.03,Z+1.51*Math.sin(a),.27+rand()*.13,hues[j%3]);
  }
  for(const z of [-5.66,-.99]){
    cyl(0xb55f3d,17.73,.192,z,.206,.142,.47);
    cyl(0xe69b6a,17.73,.415,z,.223,.212,.085);
    bloom(17.73,.39,z,.313,0xff9c93);
  }
  c.bake().castShadow=true; plants.bake().castShadow=true;
  return lights;
}


function furnish(group,lit){
  const c=craft(group,'oak-and-brass-counter'), {box,cyl,ring,oval,rod}=c;
  const glass=craft(group,'glass',{transparent:true,opacity:.19,roughness:.09,depthWrite:false});
  function display(id,x,y,z,size,angle=-PI/2) {
    const g=serving(id,size);g.position.set(x,y,z);g.rotation.y=angle;group.add(g);
  }
  // Showcase, elevated cakestands and bell jars. Both sides of the display are finished.
  box(teal,18.68,.388,-4.3,.451,.711,2.12);
  for(let i=0;i<19;i++)box(sea,18.908,.4,-5.296+i*.111,.026,.61,.043);
  box(oak,18.68,.755,-4.30,.53,.066,2.211);
  for(const [i,id] of ['strawberry_cake','blueberry_donut','croissant'].entries()){
    const z=-5.014+i*.70,y=i===1?1.057:.91;
    cyl(gold,18.668,(y+.79)/2,z,.033,.096,y-.79);
    cyl(milk,18.668,y,z,.213,.183,.026,null,32);
    display(id,18.668,y+.014,z,2.06);
    glass.cyl(0xbbf6ff,18.668,y+.078,z,.204,.207,.15,null,32);
    glass.form(new THREE.SphereGeometry(.205,24,12,0,2*PI,0,PI/2),0xe2fcff,18.668,y+.15,z,1,.91,1);
    oval(gold,18.668,y+.359,z,.029,.03,.029);
  }
  // Glass case and register are kept within the original collision footprints.
  box(pine,21.18,.45,-4.05,.739,.84,2.91);
  box(oak,21.18,.877,-4.05,.813,.096,2.96);
  for(let i=0;i<25;i++)box(sea,20.8,.448,-5.429+i*.115,.045,.665,.082);
  for(const y of [.131,.802])box(gold,20.78,y,-4.05,.051,.036,2.898);
  for(const y of [.937,1.194,1.456]){
    if(y<1.3)box(milk,21.148,y,-4.42,.666,.027,2.024);
    else glass.box(0xe1fafa,21.148,y,-4.42,.676,.018,2.024);
    box(gold,20.812,y,-4.42,.021,.029,2.025);
  }
  glass.box(0xe3fdff,20.823,1.198,-4.42,.012,.511,2.023);
  for(const z of [-5.43,-3.41]){
    glass.box(0xdaeeff,21.148,1.198,z,.65,.511,.012);
    for(const x of [20.815,21.477])box(gold,x,1.198,z,.024,.536,.024);
    box(gold,21.146,1.456,z,.675,.023,.024);
  }
  const shelves=[['whale_cookie','salt_bagel','croissant','matcha_mochi','egg_tart'],['egg_tart','matcha_mochi','blueberry_donut','strawberry_cake','peach_yogurt']];
  shelves.forEach((row,j)=>row.forEach((id,i)=>{
    const y=.956+j*.257,z=-5.217+i*.398;
    box(0xb0774f,21.137,y,z,.539,.012,.353);
    for(const x of [21.019,21.27])display(id,x,y+.009,z,id==='strawberry_cake'||id==='peach_yogurt'?1.46:1.76);
  }));
  box(teal,21.12,1.001,-3.02,.39,.143,.418);
  box(sky,21.20,1.152,-3.02,.221,.195,.37,[0,0,-.22]);
  box(pine,21.079,1.179,-3.02,.025,.104,.301,[0,0,-.22]);
  for(let i=0;i<6;i++)box(i===5?coral:milk,20.992,1.088,-3.146+i*.05,.06,.033,.032);
  cyl(gold,20.987,.965,-2.762,.087,.088,.045);oval(gold,20.987,.996,-2.762,.074,.057,.074);
  // Condiment shelf, ceramic storage, paper boxes and brass chalkboard trim.
  box(walnut,19.976,1.936,-5.848,2.94,1.426,.092);
  box(gold,19.976,1.936,-5.787,2.87,1.356,.038);
  const {ctx,map}=paint(group,2.81,1.30,19.976,1.936,-5.759,0,1536,720);
  box(oak,20.1,.487,-5.727,2.884,.864,.274);
  box(teal,20.1,.474,-5.742,2.884,.88,.291);
  box(walnut,20.1,.918,-5.72,2.93,.045,.348);
  for(let i=0;i<10;i++){
    const x=18.89+i*.267;
    if(i===5||i===6)continue;
    const h=.133+(i%3)*.043;
    cyl([milk,coral,sky][i%3],x,.945+h/2,-5.697,.088,.09,h);
    cyl(oak,x,.958+h,-5.697,.096,.097,.032);
    box(milk,x,.945+h/2,-5.605,.085,.065,.009);
  }
  cyl(milk,20.98,.72,-1.55,.318,.315,.048);
  cyl(teal,20.98,.375,-1.55,.041,.079,.655);
  cyl(pine,20.98,.065,-1.55,.155,.19,.055);
  display('mango_ice',21.01,.751,-1.441,1.38);
  cyl(teal,20.98,.84,-1.706,.042,.068,.184);
  for(let j=-1;j<=1;j++){
    rod(0x427045,[20.98,.91,-1.706],[20.98+j*.06,1.066-Math.abs(j)*.041,-1.706],.006);
    oval(j?coral:peach,20.98+j*.06,1.077-Math.abs(j)*.041,-1.706,.041,.05,.041);
  }
  // Small panel doors and brass pulls on the wall cupboard.
  for(let j=0;j<4;j++){
    const x=19.056+j*.69;
    box(sea,x,.495,-5.585,.658,.708,.036);
    box(teal,x,.495,-5.562,.565,.635,.022);
    oval(gold,x+(j%2?-.208:.208),.654,-5.533,.028,.028,.027);
  }
  // Highlights on the curved glass stay visible against the pale wall.
  for(let i=0;i<3;i++){
    const z=-5.014+i*.70;
    ring(gold,18.668,(i===1?1.057:.91)+.017,z,.201,.004,[PI/2,0,0]);
    const y=(i===1?1.057:.91)+.148;
    for(const side of [-1,1]){
      c.form(new THREE.TorusGeometry(.203,.0032,4,14,1.09),0xe2fff6,18.668,y,z,1,.94,1,[0,side===1?0:PI,.31,'YXZ']);
    }
  }
  c.bake().castShadow=true;glass.bake();
  let last='';
  return shop=>{
    const items=shop?.items?.length?shop.items:boardDefaults;
    const sig=JSON.stringify(items.map(it=>[it.label,it.price]));
    if(sig===last)return;last=sig;
    ctx.fillStyle='#103838';ctx.fillRect(0,0,1536,720);
    ctx.fillStyle='#ffda8d';ctx.font='bold 69px "Microsoft YaHei"';ctx.textAlign='center';
    ctx.fillText('海 风 甜 品 店',768,96);
    ctx.font='bold 36px Georgia';ctx.fillText('~   SEA   BREEZE   ~',322,83);ctx.fillText('~   PÂTISSERIE   ~',1214,83);
    ctx.fillRect(72,136,1392,3);
    const rows=Math.ceil(items.length/2);
    items.forEach((it,i)=>{
      const x=81+726*Math.floor(i/rows),y=150+(i%rows+.68)*467/rows;
      ctx.font='bold '+Math.min(54,Math.floor(425/rows))+'px "Microsoft YaHei"';ctx.textAlign='left';ctx.fillStyle='#fff3d6';
      ctx.fillText(it.label,x,y,432);
      ctx.textAlign='right';ctx.fillStyle='#ffd286';ctx.fillText(it.price+' 金币',x+636,y,191);
      if(i%rows!==rows-1){ctx.fillStyle='#507069';ctx.fillRect(x,y+20,630,2);}
    });
    map.needsUpdate=true;
  };
}

export function buildBakery(world){
  const group=new THREE.Group();group.name='seabreeze-bakery';world.root.add(group);
  const lit=new THREE.MeshStandardMaterial({color:0xffeacd,emissive:0xffc368});
  const lights=promenade(group,lit);
  shell(group,lit);
  const updateMenu=furnish(group,lit);updateMenu();
  const roof=coastalRoof(world,{shop:true,x:20.1,z:-3.4,height:B.h,width:3.8,depth:5.2});
  decoratePeak(roof,world);world.shopRoof=roof;
  const ceiling=new THREE.Group();ceiling.name='bakery-ceiling';
  const h=craft(ceiling,'milk-glass-pendants');
  h.box(0xffefd7,20.1,B.h-.01,-3.4,3.84,.036,5.24);
  for(const z of [-2.58,-4.31]){
    h.cyl(walnut,21.073,2.53,z,.012,.012,.42);
    h.cyl(teal,21.073,2.254,z,.057,.211,.171);
    h.ring(gold,21.073,2.167,z,.207,.009,[PI/2,0,0]);
    const globe=new THREE.Mesh(new THREE.SphereGeometry(.084,14,10),lit);globe.position.set(21.073,2.152,z);ceiling.add(globe);
  }
  h.bake();ceiling.visible=false;group.add(ceiling);world.shopCeiling=ceiling;
  const inside=new THREE.PointLight(0xffe1b0,2.8,6.5,1.7);
  inside.position.set(20.04,2.04,-3.48);group.add(inside);
  for(const [spot,title,x,z,r,sub] of [
    ['counter','海风甜品店',20.75,-3.96,1.04,'看看今天的菜单，选一份喜欢的甜点或面包'],
    ['showcase','甜品橱窗',18.617,-4.32,.711,'玻璃罩下有草莓蛋糕、蓝莓甜甜圈和蜂蜜可颂'],
    ['window','甜品店窗边',20.98,-1.55,.398,'在窗边歇歇脚，看看海']
  ]){
    const hs=new THREE.Mesh(new THREE.CylinderGeometry(r,r,1.63,12),new THREE.MeshBasicMaterial({transparent:true,opacity:0,depthWrite:false}));
    hs.position.set(x,.867,z);hs.name='hotspot:'+title;
    hs.userData.hotspot={title,sub,room:'bakery',spot,label:spot==='counter'?'甜品店柜台前':title,isBakery:true};
    group.add(hs);world.hotspots.push(hs);
  }
  return {roof,ceiling,updateMenu,updateLight(hour=14){
    const t=(Number(hour)%24+24)%24,dark=t<6.5||t>=19.5,dusk=t>=16.6;
    lit.emissiveIntensity=dark?1.52:dusk?.89:.4;inside.intensity=dark?3.8:dusk?2.83:1.9;
    for(const p of lights)p.intensity=dark?1.8:dusk?.92:.13;
  }};
}
