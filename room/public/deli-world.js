import * as T from './vendor/three.module.js';
import {deli as D,deliWalk,furniture} from './home-layout.js';
import {craft} from './coastal-craft.js';
import {serving,mealDefaults} from './bakery-goods.js';
import {deliName} from './deli-menu.js';

const pi=Math.PI,flat=[pi/2,0,0],front=-pi/2;
const wood=0x82412c,oak=0xc17c46,cedar=0xa35332,ink=0x482d2a,brass=0xe6a454,ivory=0xffefcf,
 plaster=0xf9d99d,red=0xb73923,orange=0xf07834,jade=0x32635b,blue=0x263f46;
function art(parent,w,h,x,y,z,yaw,W,H,paint){
  const canvas=document.createElement('canvas');canvas.width=W;canvas.height=H;
  const ctx=canvas.getContext('2d'), texture=new T.CanvasTexture(canvas);
  texture.anisotropy=4;texture.colorSpace=T.SRGBColorSpace;
  const mat=new T.MeshStandardMaterial({map:texture,roughness:.82,emissive:0xffdeab,emissiveMap:texture,emissiveIntensity:.43});
  const mesh=new T.Mesh(new T.PlaneGeometry(w,h),mat);
  mesh.position.set(x,y,z);mesh.rotation.y=yaw;parent.add(mesh);
  const redraw=fn=>{ctx.save();fn(ctx,W,H);ctx.restore();texture.needsUpdate=true};
  if(paint)redraw(paint);
  return redraw;
}
// A little porcelain whale, with steam for a blowhole.
function emblem(c,x,y,r){
  c.save();c.translate(x,y);c.scale(r,r);
  c.fillStyle='#ffdf95';c.beginPath();c.arc(0,0,1,0,pi*2);c.fill();
  c.fillStyle='#a33322';c.beginPath();c.moveTo(-.69,-.03);
  c.lineTo(.42,-.03);c.bezierCurveTo(.48,-.3,.69,-.32,.78,-.28);
  c.quadraticCurveTo(.77,-.1,.58,.04);c.quadraticCurveTo(.79,.06,.77,.31);
  c.quadraticCurveTo(.56,.29,.4,.19);c.bezierCurveTo(.13,.8,-.65,.62,-.69,-.03);c.fill();
  c.fillStyle='#fff4cf';c.beginPath();c.arc(-.42,.14,.065,0,pi*2);c.fill();
  c.strokeStyle='#a33322';c.lineWidth=.073;c.lineCap='round';
  for(const d of [-1,0,1]){
    const u=d*.24-.13;c.beginPath();c.moveTo(u,-.18);c.bezierCurveTo(u+.16,-.38,u-.12,-.44,u+.04,-.66+Math.abs(d)*.14);c.stroke();
  }
  c.restore();
}
function crest(c,w,h){
  c.fillStyle='#582922';c.fillRect(0,0,w,h);c.fillStyle='#762e20';c.fillRect(16,16,w-32,h-32);
  c.lineWidth=6;c.strokeStyle='#f8c278';c.strokeRect(13,13,w-26,h-26);
  c.strokeStyle='#ce7e42';c.lineWidth=2;c.strokeRect(23,23,w-46,h-46);
  emblem(c,h*.57,h*.5,h*.368);
  c.textAlign='center';c.textBaseline='middle';c.fillStyle='#fff0c3';
  c.font='900 155px "Microsoft YaHei",sans-serif';
  c.fillText('暖 潮 熟 食 店',w*.563,h*.533,w*.682);
  c.fillStyle='#ffcc6b';c.beginPath();c.arc(w-72,h/2,13,0,2*pi);c.fill();
}
function chalk(c,w,h,items){
  c.fillStyle='#153b39';c.fillRect(0,0,w,h);c.strokeStyle='#edc180';c.lineWidth=6;c.strokeRect(15,15,w-30,h-30);
  c.fillStyle='#ffd181';c.font='bold 74px "Microsoft YaHei"';c.textAlign='center';
  c.fillText('暖 潮   ·   今 日 现 做',w*.50,105);
  for(let i=0;i<2;i++){ c.fillRect(i? w*.745:55,75,w*.209,4); }
  items.forEach((it,i)=>{
    const x=65+(i>>2)*w*.49, y=225+(i%4)*109;
    c.fillStyle='#fff3d4';c.textAlign='left';c.font='bold 62px "Microsoft YaHei"';c.fillText(it.short||it.label,x,y,w*.316);
    c.fillStyle='#f8bd65';c.textAlign='right';c.fillText(it.price+' 金',x+w*.425,y,w*.10);
    c.fillStyle='#437068';c.fillRect(x,y+26,w*.426,2);
  });
}
function roofOf(world,g){
  // Hipped, slightly upswept glazed roof. Each successive course overlaps the one below.
  const roof=new T.Group();g.add(roof);roof.name='deli-roof';world.deliRoof=roof;
  roof.position.set(21.7,D.h,3.48);
  const c=craft(roof,'glazed-jade-tile',{side:T.DoubleSide}), f=craft(roof,'ridge-and-barges');
  const A=2.59,B=3.13, tiles=[0x235453,0x306361,0x2c5957,0x366c67,0x33615f];
  const at=(face,t,s)=>{
    const a=t*A,b=B-A+a,y=1.29*(1-t)**1.32+.135*t*(Math.abs(s)**5);
    return face%2?[s*a,y,face===1?b:-b]:[face===0?-a:a,y,s*b];
  };
  function quad(p,q,r,s,col){
    const geo=new T.BufferGeometry();
    geo.setAttribute('position',new T.Float32BufferAttribute([...p,...q,...r,...p,...r,...s],3));
    geo.computeVertexNormals();c.form(geo,col,0,0,0);
  }
  for(let n=0;n<4;n++){
    const p=at(n,1,-1), q=at(n,1,1), e=at(n,0,-1);
    for(let j=0;j<10;j++){
      const t=j/10,u=(j+1)/10, count=Math.ceil((n%2?A*u:B-A+A*u)*6.5);
      for(let k=0;k<count;k++){
        const l=k*2/count-1,r=(k+1)*2/count-1;
        const a=at(n,t,l),b=at(n,t,r),d=at(n,u,l),v=at(n,u,r);
        quad(a,b,v,d,tiles[(k*7+j*13+n)%5]);
        c.rod(0x407875,d,v,.018,true);
        if(j>0)c.rod(0x295659,a,d,.012,true);
        if(j===9)c.cyl(0x1a403e,d[0],d[1]-.02,d[2],.05,.04,.07);
      }
      for(const side of [-1,1]){
        const a=at(n,t,side),b=at(n,u,side);
        if(n%2===0)f.rod(j%2?0x1c4343:0x285754,a,b,.088);
        const v=[...a],w=[...b];v[1]-=.09;w[1]-=.09;
        f.rod(wood,v,w,.13,true);
      }
    }
    for(let j=0;j<16;j++){
      const a=at(n,1,j/8-1),b=at(n,1,(j+1)/8-1);
      for(const [col,y,r] of [[blue,-.034,.114],[brass,-.092,.031],[wood,-.153,.098]]){
        f.rod(col,[a[0],a[1]+y,a[2]],[b[0],b[1]+y,b[2]],r,true);
      }
    }
    if(n%2===0)for(const end of [p,q]){
      f.oval(brass,end[0],end[1]+.048,end[2],.079,.082,.079);
    }
  }
  f.rod(blue,[0,1.29,-.68],[0,1.29,.68],.122);
  for(const s of [-1,1])f.oval(brass,0,1.29,s*.68,.082,.087,.045);
  // Vent, staggered brickwork and copper rain cap.
  f.box(ink,1.25,.89,-1.18,.44,1.58,.48);
  for(let i=0;i<8;i++)for(let j=0;j<2;j++)
    f.box(i%3?0xac5435:0xc26d48,1.25+(j-.5)*.24,.755+.122*i,-1.18,.235,.113,.51);
  for(const y of [1.68,1.81])f.box(y>1.7?blue:plaster,1.25,y,-1.18,.61,.102,.67);
  f.cyl(wood,1.25,1.96,-1.18,.157,.193,.25);
  f.cyl(ink,1.25,2.118,-1.18,.038,.26,.145);
  const tilesMesh=c.bake(),frame=f.bake();
  // The green glaze catches a little blue skylight after sunset.
  tilesMesh.material.emissive.setHex(0x20474e);
  tilesMesh.material.emissiveIntensity=0;
  world.roofShingleMats.push(tilesMesh.material);world.roofFrameMats.push(frame.material);
  return tilesMesh.material;
}
function lane(group){
  const c=craft(group,'warm-sandstone-spur',{side:T.DoubleSide});
  const point=(t,s)=>{
    const [x,z]=deliWalk(t),[a,b]=deliWalk(t-.0001),[p,q]=deliWalk(t+.0001);
    const yaw=Math.atan2(q-b,p-a);
    return [x-Math.sin(yaw)*s,z+Math.cos(yaw)*s];
  };
  function slab(t,u,l,r,y,col){
    const pts=[point(t,l),point(u,l),point(u,r),point(t,r)];
    c.panel(col,pts.map(([x,z])=>[x,-z]),.087+y,0,-.087,0,[-pi/2,0,0]);
  }
  const stone=[0xe2c7a1,0xf6e2bf,0xebd1a8,0xf4d9b0,0xead6b5];
  for(let j=0;j<19;j++){
    const t=j/19,u=(j+1)/19,bend=j%2?.118:-.104;
    slab(t,u,-.55,.55,.026,0x9a816a);
    for(const [l,r,i] of [[-.44,bend-.009,0],[bend+.009,.44,2]])
      slab(t+.0013,u-.0013,l,r,.049,stone[(j+i)%5]);
    for(const s of [-1,1])if(s===1||j>4)slab(t+.001,u-.001,s*.453,s*.55,.057,j%2?0xca8a62:0xad6c4d);
  }
  c.box(oak,19.34,.001,D.doorZ,.5,.096,1.53);
  for(let i=0;i<3;i++)c.box(0xf1d6af,19.34,.053,D.doorZ+(i-1)*.47,.492,.014,.455);
  // Low edging leaves the path clear at ankle and shoulder height.
  for(const sign of [-1,1])for(let i=0;i<20;i++){
    if(i<(sign===1?3:8)||i>17)continue;
    const [x,z]=point((i+.5)/20,sign*(.76+Math.sin(i*72)*.056));
    if(x>18.15&&sign<0 || x>18.6&&sign>0)continue;
    const r=.16+.051*Math.sin(i*2.41);
    c.leaf(i%2?0x719844:0x48784b,x,.07,z,r,.134,r);
    for(let j=0;j<3;j++){
      const px=x+r*.62*Math.sin(j*2.3),pz=z+r*.62*Math.cos(j*2.3);
      c.leaf(j===0?0xffae35:i%2?0xf37647:ivory,px,.205,pz,.048,.041,.057);
      c.oval(0xffd145,px,.238,pz,.021,.011,.021);
    }
  }
  const [x,z]=point(.42,-1.05);
  c.box(wood,x,.46,z,.084,.96,.084);
  c.box(cedar,x,.805,z,.095,.246,.85);
  art(group,.805,.213,x-.051,.805,z,front,768,200,(ctx,w,h)=>{
    ctx.fillStyle='#733420';ctx.fillRect(0,0,w,h);ctx.fillStyle='#ffe3a1';ctx.textAlign='center';ctx.font='bold 128px "Microsoft YaHei"';ctx.fillText('熟食店  ➜',w/2,147);
  });
  c.bake().castShadow=true;
}

function lantern(g,c,x,y,z,lit){
  const light=new T.Mesh(new T.SphereGeometry(1,20,14),lit);light.scale.set(.177,.251,.177);
  light.position.set(x,y,z);g.add(light);
  c.cyl(ink,x,y+.34,z,.009,.009,.25);
  for(const s of [-1,1]){
    c.cyl(ink,x,y+s*.241,z,.09,.09,.053);
    c.cyl(brass,x,y+s*.21,z,.121,.121,.019);
  }
  for(let i=-4;i<=4;i++)c.ring(0xb33619,x,y+i*.046,z,.177*Math.sqrt(1-(i*.046/.251)**2),.005,flat);
  c.cyl(red,x,y-.361,z,.018,.052,.16);
  c.oval(brass,x,y-.282,z,.035,.036,.035);
}
function gardenPot(c,x,z,k){
  c.cyl(k?jade:wood,x,.21,z,.209,.145,.46);
  c.cyl(k?blue:cedar,x,.427,z,.228,.227,.069);
  c.ring(brass,x,.391,z,.21,.009,flat);
  c.cyl(ink,x,.458,z,.19,.19,.014);
  for(let i=0;i<22;i++){
    const a=i*2.4,r=i<9?.132:.21,y=.54+(i%4)*.055;
    const px=x+Math.cos(a)*r,pz=z+Math.sin(a)*r;
    c.leaf([jade,0x91ab44,0x4e883c][i%3],px,y,pz,.113,.19,.092,[.7,-a+1.57,.11,'YXZ']);
    if(i%3===1){
      for(let j=0;j<5;j++)c.oval(k?0xffbd47:0xff7541,px+.048*Math.cos(j*1.26),y+.164,pz+.048*Math.sin(j*1.26),.041,.031,.041);
      c.oval(ivory,px,y+.19,pz,.029,.025,.029);
    }
  }
}
function shell(g,lit){
  const c=craft(g,'cedar-joinery'),{box,cyl,rod,oval}=c;
  const glass=craft(g,'sea-windows',{roughness:.16,transparent:true,opacity:.13,depthWrite:false});
  const F=D.x0,R=D.x1,L=D.z0,H=D.h,Z=D.z1;
  // Stone plinth, flush threshold, honey-coloured staggered maple floorboards.
  box(0x745642,21.7,-.112,3.48,4.54,.297,5.73);
  for(let i=0;i<19;i++)for(let j=0;j<3;j++){
    const x=19.601+(i+.5)*4.2/19;
    const a=j===0?0:1.8*j+.44*Math.sin(i*1.61),b=j===2?5.4:1.8*(j+1)+.44*Math.sin(i*1.61);
    box([0xeab47a,0xe5a667,0xd8975a,0xf2bd86][(i+3*j)%4],x,.05,L+(a+b)/2,.218,.028,b-a-.007);
  }
  for(const z of [L,Z]){
    box(plaster,21.7,.451,z,4.2,.88,.14);box(plaster,21.7,2.53,z,4.2,.48,.14);
    const wall=z===L;
    if(wall)box(plaster,21.7,1.58,z,4.2,1.46,.14);
    else{
      glass.box(0x99dbd8,21.7,1.58,z,3.94,1.44,.025);
      for(const x of [19.85,20.52,21.18,22.19,23.16,23.55])box(wood,x,1.56,z,.07,1.47,.163);
      for(const y of [.86,1.99,2.28])box(wood,21.7,y,z,4.03,.061,.185);
      for(let i=0;i<18;i++)box(cedar,19.82+i*.219,2.135,z,.024,.259,.11);
    }
    box(wood,21.7,.136,z,4.31,.162,.19);
    box(cedar,21.7,.794,z,4.21,.094,.188);
    for(let j=0;j<23;j++)box(j%2?wood:cedar,19.71+j*.181,.471,z,.173,.57,.153);
  }
  box(plaster,R,H*.5,3.48,.15,H,5.42);
  for(let i=0;i<31;i++)box(i%2?wood:cedar,R+.075,.489,.87+i*.174,.042,.853,.167);
  for(let i=0;i<6;i++)box(oak,R+.088,1.76,L+i*1.08,.064,1.71,.077);
  for(const x of [F,R])for(const z of [L,Z]){
    box(wood,x,1.418,z,.198,2.789,.198);
    box(blue,x,.169,z,.259,.279,.26);
    box(brass,x,.34,z,.218,.045,.218);
  }
  // Left entrance is open all the way to the till. The door slides behind the wall.
  for(const [a,b] of [[L,1.31],[2.57,2.86],[5.59,Z]])box(plaster,F,1.36,(a+b)/2,.148,2.72,b-a);
  box(wood,F,2.465,3.48,.22,.59,5.51);
  for(const z of [1.268,2.614,2.825,5.623]){
    box(wood,F,1.142,z,.191,2.22,.087);box(brass,F-.103,.212,z,.024,.204,.083);
  }
  box(wood,F,.432,4.225,.18,.811,2.75);
  for(let j=0;j<23;j++)box(j%2?cedar:wood,F-.108,.422,2.97+j*.114,.062,.692,.081);
  for(const y of [.135,.719])box(ink,F-.119,y,4.225,.12,.063,2.77);
  box(oak,F-.141,.814,4.225,.433,.095,2.931);
  glass.box(0xcaf7fa,F,1.53,4.225,.018,1.345,2.76);
  for(const z of [3.76,4.71])box(wood,F,1.508,z,.08,1.376,.042);
  for(const y of [1.86,2.128])box(wood,F,y,4.225,.105,.068,2.87);
  for(let i=0;i<15;i++)box(cedar,F,1.986,2.96+i*.18,.091,.239,.025);
  // Timber corbels, copper flashing and a deep lacquered sign under the eave.
  for(const z of [L,Z]){
    box(wood,21.7,2.636,z,4.51,.194,.246);
    for(let i=0;i<11;i++)box(oak,19.7+i*.396,2.637,z+(z===L?-.222:.222),.081,.113,.31);
  }
  for(const z of [L,1.295,2.61,5.65,Z]){
    box(cedar,F-.21,2.687,z,.691,.104,.121);
    rod(oak,[F-.06,2.22,z],[F-.43,2.659,z],.072,true);
  }
  box(ink,19.18,2.456,3.48,.194,.589,3.18);
  box(brass,19.073,2.456,3.48,.029,.546,3.134);
  art(g,3.077,.504,19.053,2.456,3.48,front,1536,256,crest);
  for(const z of [1.04,5.923]){
    box(wood,19.225,2.52,z,.826,.078,.079);
    lantern(g,c,18.927,2.038,z,lit);
  }
  // Split rust-red shop curtain with inset seigaiha hems.
  cyl(brass,19.366,2.122,4.225,.019,.019,3.13,[pi/2,0,0]);
  for(let i=0;i<5;i++){
    const z=3.058+i*.584;
    const h=.422+(i===2?.055:0);
    box(red,19.37,2.129-h/2,z,.02,h,.559);
    art(g,.56,h,19.355,2.129-h/2,z,front,384,320,(ctx,w,h)=>{
      ctx.fillStyle=i%2?'#b6331c':'#cc4124';ctx.fillRect(0,0,w,h);
      if(i===2)emblem(ctx,w*.5,h*.45,100);
      ctx.strokeStyle='#f9a25e';ctx.lineWidth=4;
      for(let j=-1;j<5;j++)for(let k=0;k<4;k++){
        ctx.beginPath();ctx.arc(j*96+48,313,48-k*10,pi,2*pi);ctx.stroke();
      }
      ctx.fillStyle='#ffcb85';ctx.fillRect(0,h-16,w,6);
      for(let j=0;j<3;j++){ctx.fillStyle='#fff3b916';ctx.fillRect(j*128,0,19,h);}
    });
  }
  box(wood,19.542,.056,D.doorZ,.28,.046,1.25);
  box(0x963822,19.898,.073,D.doorZ,.454,.016,1.13);
  for(const z of [1.436,2.447])box(brass,19.896,.082,z,.447,.004,.024);
  gardenPot(c,19.02,.85,0);gardenPot(c,19.01,5.94,1);
  // Herb trough and hand-painted tile at the water-facing end.
  box(wood,21.63,.538,6.39,2.85,.28,.338);
  for(const y of [.431,.668])box(cedar,21.63,y,6.56,2.884,.065,.06);
  for(let i=0;i<22;i++){
    const x=20.32+i*.124;
    c.leaf(i%3?0x457d55:0x819946,x,.724,6.389,.127,.142,.111,[.07,i,.76]);
    if(i%2)oval(i%3?orange:ivory,x,.856,6.42,.061,.057,.073);
  }
  c.bake().castShadow=true;glass.bake();
}

function interior(group,lit){
  const c=craft(group,'steamer-kitchen'),{box,cyl,ring,oval,rod}=c;
  const glass=craft(group,'heated-case',{transparent:true,opacity:.11,depthWrite:false});
  const dish=(kind,x,y,z,size)=>{
    const meal=serving(kind,size);meal.position.set(x,y,z);meal.rotation.y=front;group.add(meal);
  };
  // Tiled stove wall, a price board, fluted timber front and stone worktop.
  for(let i=0;i<9;i++)for(let j=0;j<5;j++)
    box((i+j)%3?0xe1ead4:0xcedfc8,23.71,.928+j*.176,1.56+i*.337,.036,.171,.33);
  box(wood,23.51,.475,2.89,.414,.83,3.25);box(ink,23.49,.909,2.89,.51,.069,3.28);
  box(ink,23.6,2.161,2.91,.147,1.19,3.242);
  box(brass,23.52,2.161,2.91,.03,1.13,3.19);
  const board=art(group,3.13,1.07,23.493,2.161,2.91,front,1856,640);
  box(wood,22.68,.465,2.89,.774,.807,2.99);
  for(let i=0;i<29;i++)box(cedar,22.284,.47,1.446+i*.103,.047,.664,.058);
  box(ink,22.68,.895,2.89,.846,.107,3.034);
  box(oak,22.68,.955,2.89,.88,.051,3.07);
  for(const y of [.149,.793])box(brass,22.253,y,2.89,.033,.031,2.977);
  for(const z of [1.79,2.307]){
    for(let i=0;i<(z<2?3:2);i++){
      const y=1.066+i*.145;
      cyl(0xd89d54,22.68,y,z,.234,.231,.153,null,32);
      for(const a of [-1,1])ring(0xb36d2f,22.68,y+a*.056,z,.232,.009,flat);
      for(let j=0;j<15;j+=2)box(0xefba6b,22.68,y+.077,z+(j-7)*.028,.235+.203*Math.sin(j*pi/14),.011,.04);
    }
    oval(ink,22.68,z<2?1.449:1.303,z,.053,.029,.034);
  }
  // Brass broth pot, loop handles, ladle and small blue porcelain bowls.
  cyl(0xb4662a,22.674,1.163,3.715,.266,.219,.362);
  ring(brass,22.674,1.337,3.715,.267,.021,flat);
  cyl(0x8e3417,22.674,1.332,3.715,.25,.25,.012);
  for(const s of [-1,1])ring(ink,22.674,1.227,3.715+s*.264,.077,.017,[0,pi/2,0]);
  rod(wood,[22.59,1.313,3.67],[22.816,1.635,3.568],.014);
  for(let i=0;i<5;i++){
    const y=1.012+i*.043;
    cyl(ivory,22.62,y,3.02,.153,.08,.093);ring(jade,22.62,y+.045,3.02,.15,.008,flat);
  }
  // Front case with hand-modelled dishes and a slatted warmer below.
  box(wood,19.985,.425,4.21,.562,.75,2.496);
  for(let i=0;i<14;i++)box(cedar,20.269,.437,3.07+i*.174,.023,.63,.151);
  for(const y of [.85,1.25,1.624]){
    if(y<1.5)box(oak,19.983,y,4.21,.601,.047,2.511);
    else glass.box(0xbde6e6,19.988,y,4.21,.61,.025,2.5);
    for(const x of [19.685,20.28])box(brass,x,y,4.21,.027,.046,2.52);
  }
  for(const z of [2.97,5.45])for(const x of [19.692,20.268])box(ink,x,1.235,z,.036,.791,.036);
  glass.box(0xeafcff,20.27,1.236,4.21,.018,.754,2.474);
  [['duck_rice','char_siu','dumplings','scallion_chicken'],['braised_tofu','chongqing_noodles','shrimp_rice','cheese_sandwich']].forEach((row,j)=>row.forEach((id,i)=>{
    const z=3.325+i*.59;
    cyl(ivory,19.98,.891+j*.4,z,.225,.19,.028);
    dish(id,19.98,.905+j*.4,z,2.34);
  }));
  // Window counter and stools. The centre seat shares its footprint with the route.
  const [tx,tz,tw,td]=furniture.deliTable;
  box(oak,tx,.82,tz,tw,.10,td);box(wood,tx,.756,tz,tw-.09,.081,td-.094);
  for(const x of [20.55,22.85])box(wood,x,.412,tz,.097,.81,.427);
  for(const [x,z] of [furniture.deliChair,furniture.deliSpare]){
    for(const a of [-1,1])for(const b of [-1,1])rod(wood,[x+a*.184,.06,z+b*.184],[x+a*.126,.434,z+b*.126],.026);
    cyl(wood,x,.429,z,.229,.215,.053);
    cyl(jade,x,.47,z,.207,.212,.061);ring(brass,x,.463,z,.208,.009,flat);
    box(0x974329,x,.874,5.581,.615,.009,.365);
    for(const d of [0,.036])rod(ink,[x+.222+d,.892,5.425],[x+.222+d,.892,5.742],.009);
  }
  for(let i=0;i<3;i++){
    const x=20.56+i*.123;
    cyl([jade,ivory,red][i],x,.96,5.777,.047,.063,.166);
    cyl(ink,x,1.057,5.777,.048,.052,.039);
  }
  for(let i=0;i<3;i++){
    const x=20.56+i*.92;
    box(wood,x,1.61,.891,.78,1.14,.061);
    art(group,.701,1.064,x,1.61,.929,0,384,576,(ctx,w,h)=>{
      ctx.fillStyle=['#904129','#194d4a','#ce6533'][i];ctx.fillRect(0,0,w,h);
      emblem(ctx,192,166,115);ctx.fillStyle='#ffe9b9';ctx.textAlign='center';ctx.font='bold 87px "Microsoft YaHei"';
      ctx.fillText(['烧 味','汤 面','蒸 饺'][i],192,409);
      ctx.fillRect(85,476,214,4);
    });
  }
  c.bake().castShadow=true;glass.bake();
  const ceiling=new T.Group();worldCeiling(ceiling,lit);
  group.add(ceiling);ceiling.visible=false;
  let sig='';
  return {ceiling,menu(items){
    const s=items.map(it=>it.short+it.price).join('|');if(s===sig)return;sig=s;
    board((ctx,w,h)=>chalk(ctx,w,h,items));
  }};
}
function worldCeiling(g,lit){
  const c=craft(g,'oak-beams');
  c.box(plaster,21.7,2.762,3.48,4.25,.041,5.41);
  for(let i=0;i<7;i++)c.box(wood,21.7,2.686,.92+i*.851,4.194,.121,.104);
  for(const z of [1.858,4.923]){
    c.cyl(ink,21.49,2.562,z,.014,.014,.397);
    c.cyl(jade,21.49,2.31,z,.072,.273,.193);
    c.ring(brass,21.49,2.214,z,.27,.012,flat);
    const bulb=new T.Mesh(new T.SphereGeometry(.089,16,10),lit);bulb.position.set(21.49,2.206,z);g.add(bulb);
  }
  c.bake();
}
export function buildDeli(world){
  const group=new T.Group();group.name='warm-tide-deli';world.root.add(group);
  const lit=new T.MeshStandardMaterial({color:0xff7334,emissive:0xff6621});
  lane(group);shell(group,lit);const glaze=roofOf(world,group);
  // Warmth from the entrance lamp and the case. No extra shadow maps.
  const doorway=new T.PointLight(0xffbc6a,0,4.85,1.68);
  doorway.position.set(18.15,1.56,1.40);
  const warmer=new T.PointLight(0xffcc8a,0,4.18,1.67);
  warmer.position.set(18.77,1.72,4.70);
  group.add(doorway,warmer);
  const inside=interior(group,lit);world.deliCeiling=inside.ceiling;inside.menu(mealDefaults);
  const warm=new T.PointLight(0xffc58c,2.8,6.1,1.75);warm.position.set(21.365,2.186,3.46);group.add(warm);
  for(const [spot,title,x,z,r,sub] of [
    ['counter',deliName,22.502,2.825,.82,'到柜台点一份热菜，窗边坐下慢慢吃'],
    ['showcase','熟食暖柜',19.91,4.21,.94,'玻璃后摆着脆皮烧鸭饭、蜜汁叉烧和热腾腾的饺子'],
    ['window','熟食店临海窗座',21.7,5.556,.58,'从这里看船和远处的小岛'],
    ['counter','暖潮菜单',19.215,3.46,.39,'看看今天的熟食和价格']
  ]){
    const hs=new T.Mesh(new T.CylinderGeometry(r,r,title==='暖潮菜单'?.56:1.56,12),new T.MeshBasicMaterial({transparent:true,opacity:0,depthWrite:false}));
    hs.position.set(x,title==='暖潮菜单'?2.45:.88,z);hs.name='hotspot:'+title;
    hs.userData.hotspot={title,sub,room:'deli',spot,label:title,isDeli:true};group.add(hs);world.hotspots.push(hs);
  }
  const steam=new T.Group();group.add(steam);
  const hotPlate=new T.Group();group.add(hotPlate);
  hotPlate.position.set(furniture.deliChair[0]-.028,1.02,furniture.deliTable[1]-.03);
  for(let i=0;i<4;i++)hotPlate.add(new T.Mesh(new T.SphereGeometry(1,10,7),
    new T.MeshBasicMaterial({color:0xfff5dd,transparent:true,depthWrite:false})));
  for(let i=0;i<9;i++){
    steam.add(new T.Mesh(new T.SphereGeometry(1,8,6),new T.MeshBasicMaterial({transparent:true,depthWrite:false,color:0xfff2d5})));
  }
  return {
    update(life,hour,her){
      hotPlate.visible=her?.room==='deli'&&her.spot==='window'&&her.pose==='sit'&&!her.walking&&
        ['dumplings','chongqing_noodles','duck_rice'].includes(life?.snack);
      inside.menu(life?.deli?.items||mealDefaults);
      const dusk=T.MathUtils.smoothstep(Math.abs((hour??13)-12.5),4.1,6.4);
      glaze.emissiveIntensity=dusk*.51;
      lit.emissiveIntensity=.53+dusk*1.13;
      warm.intensity=2.44+dusk*1.91;
      doorway.intensity=.18+dusk*3.9;
      warmer.intensity=.16+dusk*2.26;
    },
    frame(t){
      if(hotPlate.visible)hotPlate.children.forEach((p,i)=>{
        const u=(t*.00066+i*.25)%1;
        p.position.set(.044*Math.cos(i*pi+u*5),u*.202,.034*Math.sin(i*3+u*4));
        p.scale.set(.012+u*.025,.042+u*.024,.016+u*.013);
        p.material.opacity=.105*Math.sin(pi*u);
      });
      steam.children.forEach((p,i)=>{
        const u=(t*.00047+i*.382)%1;
        p.position.set(22.67+.058*Math.cos(i*2.4+u*6),1.365+u*.47,(i%2?3.72:1.79)+.098*Math.sin(i*2+u*4));
        p.scale.set(.046+.048*u,.075+.09*u,.05+.045*u);
        p.material.opacity=.112*Math.sin(pi*u);
      });
    }
  };
}

