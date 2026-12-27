import {craft} from './coastal-craft.js';
import * as T from './vendor/three.module.js';

// Garden canopy. The silhouettes and their shadows are made by the same branches
// and folded leaves. Each family of shapes is drawn in one instanced batch.
export function seasideTrees(parent, trees, groundAt, beds) {
  groundShade(parent,trees,beds);
  let seed=11783;
  const rnd=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
  const V=T.Vector3, up=new V(0,1,0), tau=2*Math.PI;
  const wood=[], sprays=[], trunk=new T.CylinderGeometry(.60,1,1,7);
  function stem(from,to,width){
    const d=to.clone().sub(from), l=d.length();
    wood.push([new T.Matrix4().compose(from.clone().lerp(to,.5),
      new T.Quaternion().setFromUnitVectors(up,d.normalize()),new V(width,l,width)),
      new T.Color(width>.04?0x684330:0x855838)]);
  }
  // A curved spray of two-sided, tapered leaves, with a lighter upper fold.
  const points=[],normals=[],colors=[],ix=[];
  for(let i=0;i<11;i++){
    const a=i*2.4, axis=new V(Math.cos(a),.27+rnd()*.78,Math.sin(a)).normalize();
    const l=.098+rnd()*.089, w=l*(.19+.16*rnd()), cross=new V(-Math.sin(a),0,Math.cos(a)).multiplyScalar(w);
    const start=new V(0,i*.014,0).addScaledVector(axis,rnd()*.036);
    const mid=start.clone().addScaledVector(axis,l*.49);
    const tip=start.clone().addScaledVector(axis,l);tip.y-=l*.17;
    const left=mid.clone().sub(cross),right=mid.clone().add(cross);mid.y+=w*.43;
    const b=points.length/3, shade=.77+rnd()*.29;
    for (const [p,side,light] of [[start,0,.69],[left,-1,.95],[mid,0,1],[right,1,.9],[tip,0,1.14]]) {
      points.push(...p.toArray());
      const normal=new V(axis.x*.29,1,axis.z*.29).addScaledVector(cross,side*.4/w).normalize();
      normals.push(...normal.toArray());colors.push(shade*light,shade*light,shade*light);
    }
    ix.push(b,b+2,b+1,b+2,b+4,b+1,b,b+3,b+2,b+3,b+4,b+2);
  }
  const leaves=new T.BufferGeometry();
  for(const [name,data] of [['position',points],['normal',normals],['color',colors]])
    leaves.setAttribute(name,new T.Float32BufferAttribute(data,3));
  leaves.setIndex(ix);
  const palette=[0x396852,0x497950,0x608b52,0x7ca052,0x91ac5c].map(n=>new T.Color(n));
  for(const [x,z,height] of trees) {
    const foot=groundAt(x,z,x<0?-1:1)-.04;
    const base=new V(x,foot,z),fork=new V(x+.045,foot+height*.42,z+.08);
    const crown=new V(x-.03,foot+height*.74,z+.18);
    stem(base,fork,.082);stem(fork,crown,.052);
    const turn=rnd()*tau;
    for(let i=0;i<13;i++){
      const a=turn+i*2.4, layer=Math.floor(i/5),reach=(.65-.115*layer)*(.83+.38*rnd());
      const dir=new V(Math.cos(a),0,Math.sin(a));
      const top=crown.clone().addScaledVector(dir,reach);
      top.y+=-.27+.39*layer+rnd()*.21;
      const start=fork.clone().lerp(crown,.12+layer*.4);
      const bend=start.clone().lerp(top,.58);bend.y-=.105;
      stem(start,bend,.035);stem(bend,top,.024);
      for(let j=0;j<5;j++){
        const b=turn+j*2.4+i,spread=.19+rnd()*.16;
        const end=top.clone().add(new V(spread*Math.cos(b),.025+rnd()*.32,spread*Math.sin(b)));
        const twig=bend.clone().lerp(top,.56+rnd()*.44);
        stem(twig,end,.0105);
        for (let k=0;k<3;k++){
          const pos=twig.clone().lerp(end,.42+k*.30);
          pos.x+=(rnd()-.5)*.18;pos.z+=(rnd()-.5)*.18;
          const q=new T.Quaternion().setFromEuler(new T.Euler((rnd()-.5)*2.18,rnd()*tau,(rnd()-.5)*1.92,'YXZ'));
          const scale=.77+rnd()*.53;
          const tint=palette[T.MathUtils.clamp(Math.floor((pos.y-crown.y+.35)*2.8+rnd()*1.5),0,4)];
          sprays.push([new T.Matrix4().compose(pos,q,new V(scale,scale,scale)),tint]);
        }
      }
    }
  }
  // Small shoots at the crowns break up the outline of the lower hedges too.
  for(const [x,y,z,r] of beds){
    for(let k=0;k<10;k++){
      const a=2.40*k+x, f=.30+.65*rnd();
      const pos=new V(x+Math.cos(a)*r*f,y+r*.62*Math.sqrt(1-f*f),z+Math.sin(a)*r*.81*f);
      const q=new T.Quaternion().setFromEuler(new T.Euler(.55*rnd(),-a,.49,'YXZ'));
      const scale=r*(.67+rnd()*.36);
      sprays.push([new T.Matrix4().compose(pos,q,new V(scale,scale,scale)),palette[1+k%3]]);
    }
  }
  for(const [name,geo,items,opts] of [
    ['Shore branches',trunk,wood,{}],
    ['Shore leaves',leaves,sprays,{side:T.DoubleSide,vertexColors:true,emissive:0x213618,emissiveIntensity:.22}]
  ]){
    const mesh=new T.InstancedMesh(geo,new T.MeshStandardMaterial({roughness:.94,...opts}),items.length);
    mesh.name=name;mesh.castShadow=mesh.receiveShadow=true;
    items.forEach(([m,c],i)=>{mesh.setMatrixAt(i,m);mesh.setColorAt(i,c)});
    mesh.computeBoundingSphere();parent.add(mesh);
  }
}

// Ambient occlusion under the shrubs and trunks is baked once into a shared
// linear map, so it lasts into twilight and follows the slope of the banks.
function groundShade(parent,trees,beds) {
  const canvas=document.createElement('canvas');
  canvas.width=1024;canvas.height=640;
  const ctx=canvas.getContext('2d');
  ctx.fillStyle='#fff';ctx.fillRect(0,0,1024,640);
  ctx.scale(1024/36,640/22);ctx.translate(9,11);
  function soft(x,z,r,density){
    const g=ctx.createRadialGradient(x,z,0,x,z,r);
    g.addColorStop(0,'rgba(0,0,0,'+density+')');
    g.addColorStop(.45,'rgba(0,0,0,'+density*.47+')');
    g.addColorStop(1,'rgba(0,0,0,0)');
    ctx.fillStyle=g;ctx.fillRect(x-r,z-r,r*2,r*2);
  }
  for(const [x,z] of trees){soft(x,z,1.42,.36);soft(x,z,.37,.78)}
  for(const [x,y,z,r] of beds)soft(x,z,r*1.53,.69);
  const tex=new T.CanvasTexture(canvas);
  tex.flipY=false;
  const terrain=parent.children[0].material;
  for(const m of parent.children){
    if(m.material!==terrain)continue;
    const geo=m.geometry, p=geo.attributes.position, uv=[];
    for(let i=0;i<p.count;i++)uv.push((p.getX(i)+9)/36,(p.getZ(i)+11)/22);
    geo.setAttribute('uv',new T.Float32BufferAttribute(uv,2));
  }
  terrain.map=tex;
}

// A closed nautical sconce. Its lamp follows the home's existing switch.
function porchLight(world) {
  const g=new T.Group();g.position.set(-.08,1.94,5.35);g.name='Entry light';world.root.add(g);
  const frame=craft(g,'Patinated brass');
  const ink=0x2b4748,gold=0xbf8850;
  frame.box(ink,-.024,0,0,.048,.24,.13);
  frame.box(gold,-.12,.127,0,.21,.032,.034);
  frame.cyl(ink,-.225,.174,0,.045,.166,.102);
  frame.cyl(gold,-.225,.119,0,.17,.17,.015);
  frame.cyl(ink,-.225,-.127,0,.122,.082,.048);
  frame.cyl(gold,-.225,-.108,0,.129,.129,.012);
  for(let i=0;i<6;i++){
    const a=i*Math.PI/3;
    frame.cyl(ink,-.225+.109*Math.sin(a),.006,.109*Math.cos(a),.009,.009,.23);
  }
  frame.bake();
  const opal=new T.MeshStandardMaterial({color:0xffefcb,emissive:0xffbc60,emissiveIntensity:0});
  const globe=new T.Mesh(new T.CylinderGeometry(.104,.092,.225,20),opal);
  globe.position.x=-.225;g.add(globe);
  const lamp=new T.PointLight(0xffb66e,0,3.6,1.65);
  lamp.position.set(-.39,-.11,0);g.add(lamp);
  return (h,on)=>{
    const dark=1-T.MathUtils.smoothstep(h,6.1,7.9)+T.MathUtils.smoothstep(h,16.8,19.35);
    const glow=on?dark:0;
    lamp.intensity=2.68*glow;opal.emissiveIntensity=2.15*glow;
  };
}

// Filter the sun on broad receivers only. Three r160's stock soft PCF uses a
// fixed 1-texel footprint even when LightShadow.radius is changed. Estimate
// separation in metres first, then sample a stable disc. No screen-space noise.
const depthSpan=60, shadowWidth=36;
function softSunChunk(){
  const src=T.ShaderChunk.shadowmap_pars_fragment;
  const i=src.indexOf('#elif defined( SHADOWMAP_TYPE_PCF_SOFT )',src.indexOf('float getShadow('));
  const j=src.indexOf('#elif defined( SHADOWMAP_TYPE_VSM )',i);
  if(i<0||j<=i)return src;
  return src.slice(0,i)+`#elif defined( SHADOWMAP_TYPE_PCF_SOFT )
    vec2 texel = 1.0 / shadowMapSize;
    vec2 dir = vec2(1.0, 0.0);
    mat2 spin = mat2(-.737369, .675490, -.675490,-.737369);
    float depthSum=0., weight=0.;
    for(int k=0;k<8;k++) {
      vec2 offset=texel * dir * sqrt(float(k)*2.0);
      float dz=(shadowCoord.z-unpackRGBAToDepth(texture2D(shadowMap, shadowCoord.xy+offset))) * ${depthSpan.toFixed(1)};
      float cover=smoothstep(.03,.27,dz);
      depthSum+=clamp(dz,0.,6.)*cover;
      weight+=cover;
      dir=spin*dir;
    }
    float separation=depthSum/max(1.0,weight);
    float radius=1.15 + separation * .0105 * shadowMapSize.x / ${shadowWidth.toFixed(1)};
    float sum=0.;
    for(int k=0;k<24;k++){
      vec2 offset=texel * radius * dir * sqrt((float(k)+.5)/24.);
      sum+=texture2DCompare(shadowMap,shadowCoord.xy+offset,shadowCoord.z);
      dir=spin*dir;
    }
    shadow=sum/24.;
  `+src.slice(j);
}
const sunChunk=softSunChunk();

function plaster(){
  // Linear, tileable mineral grain. Mipmaps keep the distant facade quiet.
  const n=256, bytes=new Uint8Array(n*n*4);
  let seed=129;
  for(let i=0;i<n*n;i++){
    seed=(Math.imul(seed,1664525)+1013904223)>>>0;
    const v=seed>>>24;
    bytes.set([v,v,v,255],i*4);
  }
  const tex=new T.DataTexture(bytes,n,n);
  tex.wrapS=tex.wrapT=T.RepeatWrapping;
  tex.generateMipmaps=true;
  tex.minFilter=T.LinearMipmapLinearFilter;tex.magFilter=T.LinearFilter;tex.needsUpdate=true;
  return tex;
}

function lightReceivers(world,roof){
  const wall=world.mats.wall;
  const receivers=new Set([wall]);
  world.root.traverse(m=>{
    if(!m.isMesh||!m.receiveShadow||!m.material?.isMeshStandardMaterial)return;
    if(m.material.transparent)return;
    if(m.geometry.type==='PlaneGeometry'&&m.rotation.x< -1.5 ||
       ['sea-glass-storefront','sandstone-and-terrace','warm-sandstone-spur','cedar-joinery','steamer-kitchen'].includes(m.name) ||
       (m.parent?.name==='Coastal side gardens'&&!m.isInstancedMesh))receivers.add(m.material);
  });
  const grain=plaster();
  for(const m of receivers){
    const facade=m===wall;
    m.customProgramCacheKey=()=>facade?'limewash-v1':'sunlight-v1';
    m.onBeforeCompile=shader=>{
      if(world.quality!=='low'){
        shader.fragmentShader=shader.fragmentShader.replace('#include <shadowmap_pars_fragment>',sunChunk);
      }
      if(!facade)return;
      shader.uniforms.uRoof=roof;
      shader.uniforms.uChalk={value:grain};
      const vars='varying vec3 vStone; varying vec3 vAxis;\n';
      shader.vertexShader=vars+shader.vertexShader.replace('#include <begin_vertex>',
        '#include <begin_vertex>\nvStone=(modelMatrix*vec4(position,1.)).xyz;vAxis=mat3(modelMatrix)*normal;');
      shader.fragmentShader=vars+'uniform float uRoof; uniform sampler2D uChalk;\n'+shader.fragmentShader
        .replace('#include <color_fragment>',`#include <color_fragment>
          vec2 stoneUV=vec2(abs(vAxis.x)>.5?vStone.z:vStone.x,vStone.y);
          float powder=texture2D(uChalk,stoneUV*.81).r-.5;
          float lime=texture2D(uChalk,stoneUV*.074).r-.5;
          diffuseColor.rgb*=1.+powder*.091+lime*.039;
        `)
        .replace('#include <opaque_fragment>',`
          // Diffuse skylight, a warm ground bounce and a tight contact line.
          float high=smoothstep(0.,2.8,vStone.y);
          float rim=1.-smoothstep(0.,.115,vStone.y);
          float hem=1.-smoothstep(0.,.60,vStone.y);
          float eave=uRoof*smoothstep(2.35,2.84,vStone.y);
          outgoingLight*=mix(vec3(.985,.943,.886),vec3(1.05,1.064,1.09),high);
          outgoingLight*=1.-.16*hem-.20*rim-.16*eave;
          #include <opaque_fragment>
        `);
    };
  }
}

// Sun, sky, diffuse sand reflection, fog. Colours are blended in linear light.
const stops=[
  [0,    0x9cc0ff,.18, 0x7898c5,0x414058,.21,0x0c1828],
  [5.5,  0xaacaff,.17, 0x86a2d4,0x4e4859,.24,0x15273e],
  [6.5,  0xffbf95,.34, 0xaaaed4,0xa87569,.52,0xa89396],
  [7.6,  0xffd9a6,1.45,0xd0ddf8,0xd6ac8d,.82,0xdac8b6],
  [10.5, 0xfff0da,2.24,0xc6e2ff,0xdebf99,.78,0xb3cfdf],
  [14,   0xfff2dc,2.34,0xc2deff,0xdec3a1,.79,0xb3cfdf],
  [16.3, 0xffe7c4,1.99,0xc1dcfa,0xd4b391,.82,0xc7ced0],
  [17.7, 0xffc488,1.48,0xbad2f7,0xe3b796,.86,0xe2b69b],
  [18.6, 0xffa368,.86, 0xa8b9ee,0xdf9482,.69,0xe19375],
  [19.4, 0xffa088,.26, 0x9daee2,0xac8286,.51,0x9f7b91],
  [20.5, 0x9cc0ff,.18, 0x7898c5,0x414058,.21,0x0c1828],
  [24,   0x9cc0ff,.18, 0x7898c5,0x414058,.21,0x0c1828]
];

export function coastalLight(world,renderer) {
  const {sun,hemi,scene}=world;
  const lerp=T.MathUtils.lerp, tint=new T.Color(), roof={value:1};
  const half=shadowWidth/2;
  Object.assign(sun.shadow.camera,{left:-half,right:half,bottom:-14,top:14,near:2,far:2+depthSpan});
  sun.shadow.camera.updateProjectionMatrix();
  sun.shadow.bias=-.00022;sun.shadow.normalBias=.021;
  sun.target.position.set(8.4,.8,.35);
  lightReceivers(world,roof);
  const roofs=[world.roof,world.shopRoof,world.deliRoof].filter(Boolean);
  let lastRoof='', lastMinute=-1;
  function refreshRoof(){
    const opaque=world.roofMode!=='translucent';
    const key=roofs.map(group=>group.visible&&opaque?'1':'0').join('');
    if(lastRoof===key)return;
    lastRoof=key;
    roof.value=world.roof?.visible&&opaque?1:0;
    for(const group of roofs)group.traverse(o=>{
      if(o.isMesh)o.castShadow=opaque&&group.visible&&o.name!=='moonlit-windows';
    });
    renderer.shadowMap.needsUpdate=true;
  }
  refreshRoof();
  const lantern=porchLight(world);
  // The reflection probe was baked at noon. Fade its indirect contribution
  // independently of warm lamps, including freshly instantiated garden pieces.
  const environment=new Map();
  const collect=root=>root?.traverse(o=>{
    const m=o.material;
    if(m?.isMeshStandardMaterial&&!m.envMap&&!environment.has(m))environment.set(m,m.envMapIntensity);
  });
  for (const name of ['Coastal side gardens','seabreeze-bakery','warm-tide-deli','house-sloped-roof','Entry light']) {
    collect(world.root.getObjectByName(name));
  }
  environment.set(world.mats.wall,world.mats.wall.envMapIntensity);
  let garden;
  function setTime(hour,lit){
    const h=Number.isFinite(hour)?hour:12;
    const i=stops.findIndex(row=>row[0]>h);
    const a=stops[i-1],b=stops[i],t=T.MathUtils.smoothstep(h,a[0],b[0]);
    const hue=(to,index)=>to.set(a[index]).lerp(tint.set(b[index]),t);
    hue(sun.color,1);sun.intensity=lerp(a[2],b[2],t);
    hue(hemi.color,3);hue(hemi.groundColor,4);hemi.intensity=lerp(a[5],b[5],t);
    hue(scene.fog.color,6);
    lantern(h,lit);
    const minute=Math.floor(h*60);
    const newGarden=garden?.parent?garden:scene.getObjectByName('feiyu-kitchen-garden');
    if(newGarden!==garden){garden=newGarden;collect(garden);lastMinute=-1}
    if(minute===lastMinute)return false;
    lastMinute=minute;
    const daylight=T.MathUtils.smoothstep(h,5.85,9)*(1-T.MathUtils.smoothstep(h,16.5,20.6));
    const reflection=.135+.68*daylight;
    for(const [m,k] of environment)m.envMapIntensity=k*reflection;
    const angle=T.MathUtils.clamp((h-6)/12,0,1)*Math.PI;
    // Keep the evening azimuth and cover the entire bakery in the light frustum.
    sun.position.set(18*Math.cos(angle)-6.4,3+14*Math.sin(angle),8.6)
      .normalize().multiplyScalar(32).add(sun.target.position);
    sun.castShadow=world.quality!=='low'&&h>=6.5&&h<20.5;
    renderer.shadowMap.needsUpdate=true;
    return true;
  }
  return {setTime,refreshRoof};
}
