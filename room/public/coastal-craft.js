import * as T from './vendor/three.module.js';

// Bake small coloured components once. Each static assembly costs one draw call.
const V=T.Vector3, up=new V(0,1,0), tau=Math.PI*2;
const block=new T.BoxGeometry(), egg=new T.SphereGeometry(1,12,8), bud=new T.IcosahedronGeometry(1,0);
export function craft(parent,name,options={}) {
  const positions=[],normals=[],colors=[],indices=[];
  const tint=new T.Color(),p=new V(),n=new V(),m=new T.Matrix4(),normal=new T.Matrix3(),q=new T.Quaternion();
  function form(geo,color,x,y,z,sx=1,sy=1,sz=1,rotation) {
    if(Array.isArray(rotation))q.setFromEuler(new T.Euler(...rotation));
    else if(rotation)q.copy(rotation);else q.identity();
    m.compose(p.set(x,y,z),q,n.set(sx,sy,sz));
    normal.getNormalMatrix(m);
    tint.set(color);
    const a=geo.attributes.position,b=geo.attributes.normal,base=positions.length/3;
    for(let i=0;i<a.count;i++) {
      p.fromBufferAttribute(a,i).applyMatrix4(m);n.fromBufferAttribute(b,i).applyNormalMatrix(normal);
      positions.push(p.x,p.y,p.z);normals.push(n.x,n.y,n.z);colors.push(tint.r,tint.g,tint.b);
    }
    if(geo.index)for(const i of geo.index.array)indices.push(base+i);
    else for(let i=0;i<a.count;i++)indices.push(base+i);
  }
  const box=(...args)=>form(block,...args), oval=(...args)=>form(egg,...args), leaf=(...args)=>form(bud,...args);
  const cyl=(color,x,y,z,top,bottom,h,rot,seg=20)=>form(new T.CylinderGeometry(top,bottom,h,seg),color,x,y,z,1,1,1,rot);
  const ring=(c,x,y,z,r,t,rot)=>form(new T.TorusGeometry(r,t,6,28),c,x,y,z,1,1,1,rot);
  function rod(c,a,b,r,flat=false) {
    const d=new V(...b).sub(new V(...a)),v=new V(...a).addScaledVector(d,.5);
    const len=d.length(),rot=new T.Quaternion().setFromUnitVectors(up,d.normalize());
    if(flat)box(c,v.x,v.y,v.z,r,len,r,rot);
    else cyl(c,v.x,v.y,v.z,r,r,len,rot,10);
  }
  function panel(c,pts,thick,x,y,z,rot) {
    const s=new T.Shape(pts.map(a=>new T.Vector2(...a)));
    s.closePath();
    form(new T.ExtrudeGeometry(s,{depth:thick,bevelEnabled:false}),c,x,y,z,1,1,1,rot);
  }
  function bake() {
    const g=new T.BufferGeometry();
    for(const [id,arr] of [['position',positions],['normal',normals],['color',colors]])g.setAttribute(id,new T.Float32BufferAttribute(arr,3));
    g.setIndex(indices);g.computeBoundingSphere();
    const obj=new T.Mesh(g,new T.MeshStandardMaterial({vertexColors:true,roughness:.76,...options}));
    obj.receiveShadow=true;obj.name=name;parent.add(obj);return obj;
  }
  return {box,cyl,oval,leaf,ring,rod,form,panel,bake};
}

const milk=0xffedcb, chalk=0xfff7e7, ink=0x1f4149, copper=0xb57443, gold=0xf4b354;
const slate=[0x376578,0x396578,0x416f7e,0x467583,0x407282,0x477889];
const clay=[0xb34e37,0xd76c48,0xc2583e,0xd67751,0xd66849,0xcc5e42];

// Local ridge along X. The shop turns its gable to the garden gate.
export function coastalRoof(world,{shop=false,x,z,height,width,depth}) {
  const root=new T.Group();root.name=shop?'bakery-sloped-roof':'house-sloped-roof';
  root.position.set(x,height,z);world.root.add(root);
  const roof=craft(root,'layered-slates'), wood=craft(root,'painted-joinery'),trim=craft(root,'eaves-and-flashing');
  const glazing=craft(root,'moonlit-windows',{emissive:0xffad45,emissiveIntensity:0});
  const r=depth/2+(shop?.27:.38), w=width+(shop?.68:.86), rise=shop?1.43:2.26;
  const ridge=rise+.035,pitch=Math.atan2(rise,r),span=Math.hypot(r,rise);
  const palette=shop?clay:slate, edge=shop?0x873831:0x213e50;
  // A staggered course of rounded slate ends. Clipped half tiles close alternate rows.
  const rows=shop?10:16,cols=shop?12:34,tw=w/cols,th=span/rows;
  const tileShapes=new Map();
  function scallop(width) {
    let key=width.toFixed(3);
    if(!tileShapes.has(key)){
      const a=width/2-.004, s=new T.Shape();
      s.moveTo(-a,th*.04);s.lineTo(a,th*.04);s.lineTo(a,-th*.74);
      s.bezierCurveTo(a,-th*1.05,-a,-th*1.05,-a,-th*.74);s.closePath();
      const geo=new T.ExtrudeGeometry(s,{depth:.032,bevelEnabled:false,curveSegments:6});
      geo.rotateX(-Math.PI/2);tileShapes.set(key,geo);
    }
    return tileShapes.get(key);
  }
  for(const sign of [-1,1]){
    const rot=[pitch,sign<0?Math.PI:0,0,'YXZ'];
    roof.box(edge,0,ridge-rise/2,sign*r/2,w,.105,span,[sign*pitch,0,0]);
    for(let j=0;j<rows;j++){
      const start=j%2?-.5:0;
      for(let k=start;k<cols;k++){
        const left=Math.max(0,k),right=Math.min(cols,k+1),l=j*th;
        const index=(j*37+Math.round(k*17)+j*Math.round(k*3)+24)%palette.length;
        roof.form(scallop((right-left)*tw),palette[index],(left+right-cols)*tw/2,
          ridge-l*Math.sin(pitch)+.053*Math.cos(pitch),sign*(l*Math.cos(pitch)+.053*Math.sin(pitch)),1,1,1,rot);
      }
    }
    trim.box(milk,0,-.022,sign*r,w+.07,.188,.096);
    trim.box(edge,0,.059,sign*(r+.037),w+.1,.068,.095);
    trim.box(copper,0,-.077,sign*(r+.052),w+.07,.022,.016);
    // Closed soffit and bracket tails under the overhang.
    trim.box(milk,0,.005,sign*(r-.17),w,.08,.34);
    for(let i=0;i<=(shop?6:16);i++){
      const xx=(i/(shop?6:16)-.5)*(w-.34);
      trim.box(shop?0x387072:0x80543f,xx,-.073,sign*(r-.19),.083,.124,.32);
    }
    const gx=sign*(width/2+.084), L=depth/2+.07;
    wood.panel(milk,[[-L,0],[L,0],[L,.13],[0,ridge],[-L,.13]],.13,gx-sign*.13,0,0,[0,sign*Math.PI/2,0]);
    for(let j=0;j<Math.floor((ridge-.05)/.15);j++){
      const y=.08+j*.15,wide=Math.min(L,(ridge-y-.06)/Math.tan(pitch));
      wood.box(j%2?0xf0d9ad:0xf6e2bc,gx+sign*.009,y,0,.024,.138,wide*2);
    }
    trim.box(chalk,gx,.052,0,.085,.16,depth+.27);
    for(const side of [-1,1]){
      trim.box(chalk,sign*(w/2+.02),ridge-rise/2-.008,side*r/2,.125,.235,span+.04,[side*pitch,0,0]);
      trim.box(edge,sign*(w/2+.025),ridge-rise/2+.09,side*r/2,.16,.065,span+.09,[side*pitch,0,0]);
      trim.box(shop?0x3a7b76:0x52818a,gx+sign*.045,ridge-rise/2-.115,side*r/2,.1,.11,span-.2,[side*pitch,0,0]);
    }
    if(!shop || sign>0){
      const R=shop?.295:.45,cy=shop?.58:.93;
      glazing.cyl(0x335666,gx+sign*.045,cy,0,R,R,.07,[0,0,Math.PI/2],32);
      wood.ring(chalk,gx+sign*.09,cy,0,R,.059,[0,Math.PI/2,0]);
      wood.ring(copper,gx+sign*.109,cy,0,R-.057,.012,[0,Math.PI/2,0]);
      wood.box(milk,gx+sign*.095,cy,0,.05,R*1.88,.048);
      wood.box(milk,gx+sign*.095,cy,0,.05,.048,R*1.88);
    }
  }
  trim.cyl(edge,0,ridge+.06,0,.108,.108,w+.18,[0,0,Math.PI/2]);
  for(let i=0;i<=cols;i++)trim.ring(shop?0xe08857:0x668e92,(i-cols/2)*tw,ridge+.06,0,.108,.011,[0,Math.PI/2,0]);
  // Dormer cheeks end exactly where the pitched roof meets the lower roof.
  function dormer(cx,sign,wide) {
    const face=r-.88,base=ridge-face*Math.tan(pitch)+.055;
    const h=.99,peak=h+.66,a=wide/2;
    const sideDepth=h/Math.tan(pitch),topDepth=peak/Math.tan(pitch);
    wood.panel(milk,[[-a,0],[a,0],[a,h],[0,peak],[-a,h]],.115,cx,base,sign*(face-.115),[0,sign<0?Math.PI:0,0]);
    for(const s of [-1,1]){
      wood.panel(0xf1d2a1,[[0,0],[0,h],[sign*sideDepth,h]],.066,cx+s*a-.033,base,sign*face,[0,Math.PI/2,0]);
      const bevel=Math.atan2(.66,a), length=Math.hypot(a,.66);
      const ra=[0,0,-s*bevel];
      roof.box(edge,cx+s*a/2,base+h+.33,sign*(face-topDepth/2+.1),length+.24,.095,topDepth+.2,ra);
      trim.box(chalk,cx+s*a/2,base+h+.33-.028,sign*(face+.20),length+.28,.139,.087,ra);
      trim.box(0x50878a,cx+s*a/2,base+h+.33+.052,sign*(face+.2),length+.30,.054,.13,ra);
      for(let k=0;k<5;k++)roof.box(0x58818b,cx+s*a/2,base+h+.39,sign*(face+.065-k*.45),length+.19,.025,.04,ra);
      wood.box(0x398184,cx+s*(a-.16),base+.5,sign*(face+.021),.25,.79,.05);
      for(let j=0;j<6;j++)wood.box(0x609e99,cx+s*(a-.16),base+.21+j*.108,sign*(face+.055),.21,.036,.025);
    }
    glazing.box(0x335666,cx,base+.51,sign*(face+.013),wide-.62,.775,.038);
    for(const i of [-1,0,1]){
      wood.box(chalk,cx+i*(a-.31),base+.51,sign*(face+.054),i?.057:.04,.845,.063);
      wood.box(chalk,cx,base+.51+i*.394,sign*(face+.05),wide-.58,i?.065:.036,.062);
    }
    trim.box(copper,cx,base+.10,sign*(face+.063),wide+.05,.093,.20);
    wood.box(0x205e62,cx,base+.13,sign*(face+.16),wide-.30,.176,.208);
    wood.box(0x4b8a84,cx,base+.217,sign*(face+.16),wide-.25,.033,.241);
    for(let k=-5;k<=5;k++){
      const x=cx+k*(wide-.47)/10,y=base+.242+.025*Math.sin(k*2),z=sign*(face+.183);
      wood.leaf(k%2?0x508442:0x668d43,x,y,z,.122,.081,.105);
      for(let j=0;j<3;j++)wood.leaf([0xff8f7e,0xffdf6f,0xfffaf4][(k+6)%3],x+.037*Math.cos(j*2.1),y+.064,z+.037*Math.sin(2.1*j),.051,.044,.046);
    }
    trim.cyl(0x36707a,cx,base+1.178,sign*(face+.038),.138,.138,.062,[Math.PI/2,0,0]);
    trim.ring(chalk,cx,base+1.178,sign*(face+.075),.138,.024);
  }
  if(!shop){
    for(const c of [-4.55,0,4.47])dormer(c,-1,c===0?2.09:1.87);
    for(const c of [-4.6,4.38])dormer(c,1,1.95);
    // Twin ridge-facing skylights with bevelled trim and a reflected glint.
    const skyZ=2.22, skyY=ridge-skyZ*Math.tan(pitch);
    for(const centre of [-.79,.79]){
      function pane(col,x,offset,y,w,h,thick) {
        trim.box(col,x,skyY-offset*Math.sin(pitch)+y*Math.cos(pitch),skyZ+offset*Math.cos(pitch)+y*Math.sin(pitch),w,thick,h,[pitch,0,0]);
      }
      pane(edge,centre,0,.112,1.47,2.18,.105);
      pane(0x8bc1c1,centre,0,.164,1.425,2.136,.068);
      pane(0x285867,centre,0,.204,1.30,2.02,.037);
      for(let i=-1;i<=1;i++){
        pane([0x427782,0x53919b,0x749fab][i+1],centre,i*.652,.227,1.24,.608,.014);
        pane(0x9ec5c0,centre,i*.652-.282,.238,1.23,.016,.008);
      }
      pane(0x244b52,centre,0,.24,.043,2.01,.032);
      pane(copper,centre,1.069,.178,1.47,.062,.088);
    }
    // Shallow veranda shade with real cross supports; no free-floating rails.
    for(const xx of [-6.53,-4.5,-2.52,-.54,1.48])trim.box(0x966843,xx,-.112,4.55,.079,.11,.88);
    for(let i=0;i<4;i++)trim.box(milk,-2.51,-.04,4.56+i*.126,8.25,.075,.078);
  }
  const chimneyX=shop?1.13:2.63,chimneyZ=shop?-.8:.88;
  const bottom=ridge-.72, brick=shop?0xac5840:0x98523f;
  wood.box(0xecd2ae,chimneyX,bottom+.625,chimneyZ,.63,1.25,.49);
  for(let i=0;i<9;i++){
    const y=bottom+.077+i*.137;
    for(const s of [-1,1]){
      const xx=(i%2?.11:-.11)*s;
      for(const d of [-1,1])wood.box((i+s)%3?brick:0xc4704f,chimneyX+xx/2+d*.16,y,chimneyZ+.25*s,.302+d*(-xx),.128,.028);
      wood.box(brick,chimneyX+.319*s,y,chimneyZ,.021,.128,.524);
    }
  }
  wood.box(milk,chimneyX,bottom+1.225,chimneyZ,.77,.10,.62);
  wood.box(edge,chimneyX,bottom+1.302,chimneyZ,.80,.066,.65);
  for(const dx of [-.16,.16]){
    wood.cyl(0xc8784e,chimneyX+dx,bottom+1.467,chimneyZ,.093,.13,.285);
    wood.cyl(brick,chimneyX+dx,bottom+1.62,chimneyZ,.129,.129,.072);
    wood.cyl(0x452f29,chimneyX+dx,bottom+1.66,chimneyZ,.092,.092,.009);
  }
  // Little brass whale wind vane.
  const vx=shop?-1.23:-2.24,vy=ridge+.73;
  const vane=new T.Group();
  vane.position.set(vx,0,0);vane.rotation.y=shop?-.95:.08;root.add(vane);
  const fin=craft(vane,'brass-whale');
  fin.cyl(copper,0,vy-.23,0,.023,.031,.81);
  fin.oval(gold,0,vy-.35,0,.092,.092,.092);
  fin.rod(gold,[0-.54,vy-.19,0],[0+.54,vy-.19,0],.016);
  fin.panel(gold,[[-.61,-.19],[-.46,-.115],[-.46,-.26]],.036,0,vy,-.018);
  fin.oval(gold,0-.056,vy+.007,0,.284,.139,.069);
  for(const a of [-1,1])fin.oval(gold,0+.278,vy+.067*a+.043,0,.133,.047,.045,[0,0,a*.65]);
  for(const s of [-1,1])fin.oval(ink,0-.18,vy+.037,s*.062,.019,.019,.014);
  world.roofFrameMats.push(fin.bake().material);
  const glassMat=glazing.bake().material;
  if(!shop)world.loftGlass=glassMat;
  else world.bakeryGlass=glassMat;
  world.roofShingleMats.push(roof.bake().material,wood.bake().material,glassMat);
  world.roofFrameMats.push(trim.bake().material);
  return root;
}
