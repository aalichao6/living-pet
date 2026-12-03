import {scattering} from './deep-light.js';
import {addCanopy} from './reef-canopy.js';
import {addWaterColumn} from './water-column.js';
import {createVisitors} from './ocean-visitors.js';
import {addKelp} from './sea-plants.js';
import * as THREE from './vendor/three.module.js';
import {createSchool} from './reef-fish.js';
import {addReefBed,bedHeight} from './reef-bed.js';
import {mainFloorY,deckY,stair} from './lower-layout.js';
import {bankOutline} from './side-landscape.js';
import {buildOffshore} from './offshore.js';

const waved = `
  uniform float clock;
  vec3 waves(vec2 p){
    vec4 kx=vec4(.77,.48,2.04,3.73), kz=vec4(.91,-1.55,.6,2.01);
    vec4 a=vec4(.061,.035,.019,.009);
    vec4 phase=p.x*kx+p.y*kz-clock*vec4(1.04,1.46,1.71,2.12);
    float height=dot(a,sin(phase));
    vec2 outside=max(max(vec2(-5.,-11.)-p,p-vec2(19.,${stair.entry.toFixed(2)})),0.);
    float distanceToShore=length(outside);
    float shore=clamp(distanceToShore/1.8,0.,1.);
    float gain=shore*shore*(3.-2.*shore);
    vec2 outward=outside/max(.001,distanceToShore)*sign(p-vec2(7.,-1.));
    vec2 slope=vec2(dot(a*kx,cos(phase)),dot(a*kz,cos(phase)))*gain;
    return vec3(height*gain,slope+outward*(height*6.*shore*(1.-shore)/1.8));
  }`;
const environment = scattering + `
  uniform sampler2D offshore;
  uniform sampler2D islands;
  uniform sampler2D detail;
  uniform vec3 daylight;
  vec3 coast(vec3 d){
    d=normalize(d);
    float elev=asin(clamp(d.y,-1.,1.));
    // Extend the open horizon smoothly into the far side angles of the bay.
    float yaw=atan(d.x,abs(d.z)+.0001);
    vec2 angle=degrees(vec2(yaw,elev));
    vec2 offshoreUV=clamp((angle+vec2(103.,7.))/vec2(206.,47.),0.,1.);
    return texture2D(offshore,offshoreUV).rgb*daylight;
  }
  vec3 farSea(vec3 d,float seconds){
    float angle=atan(d.x,d.z);
    float pixel=max(.00022,fwidth(d.y));
    // Project distant swells onto a level plane. At grazing angles, filter
    // crests smaller than a screen pixel back to the horizon colour.
    vec2 plane=cameraPosition.xz+d.xz*max(.75,cameraPosition.y)/max(.001,-d.y);
    vec2 ripples=texture2D(detail,plane*.052+seconds*vec2(.003,-.002)).rg-.5;
    vec2 crossSea=texture2D(detail,vec2(plane.y,-plane.x)*.113+seconds*vec2(.005,.003)).rg-.5;
    float glints=dot(ripples+.48*crossSea,vec2(.82,.57));
    vec3 waterColor=mix(vec3(.072,.192,.235),vec3(.158,.279,.308),clamp(.49+glints,0.,1.));
    waterColor+=vec3(.085,.093,.089)*smoothstep(.17,.49,glints);
    vec3 sea=mix(vec3(.127,.226,.287),waterColor,smoothstep(.001,.11,-d.y))*daylight;
    // Keep the photographic sky, but draw the skyline at display resolution.
    // The low band in the source photo contains a stretched, out-of-focus ship.
    vec3 sky=coast(normalize(vec3(d.x,max(.032,d.y),d.z)));
    vec3 color=mix(sea,sky,smoothstep(-pixel,pixel,d.y));
    // Two archipelagos flank the open water. Profiles are angular so they
    // stay registered to the horizon when walking or orbiting the house.
    vec2 uv=vec2(angle/6.2831853+.5,(d.y+.004)/.116);
    vec4 coastland=texture2D(islands,uv);
    return mix(color,coastland.rgb*daylight,coastland.a*smoothstep(-pixel,pixel,d.y)*step(d.y,.112));
  }`;
const vertex = `varying vec3 pos;
  void main(){
    vec4 w=modelMatrix*vec4(position,1.);pos=w.xyz;
    gl_Position=projectionMatrix*viewMatrix*w;
  }`;
const surfaceVertex = waved + `
  varying vec3 pos;
  void main(){
    vec4 w=modelMatrix*vec4(position,1.);
    w.y+=waves(w.xz).x;pos=w.xyz;
    gl_Position=projectionMatrix*viewMatrix*w;
  }`;
const surfaceFragment = waved + environment + `
  uniform float seaLevel;
  uniform vec3 bank[${bankOutline.length}];
  varying vec3 pos;
  void main(){
    vec2 p=pos.xz;
    if(p.y>=-11.05 && p.y<${stair.entry.toFixed(2)} && p.x>=0. && p.x<=13.2)discard;
    if(p.y>=bank[0].x && p.y<${stair.entry.toFixed(2)} && p.x>-8. && p.x<21.){
      for(int i=1;i<${bankOutline.length};i++){
        if(p.y<=bank[i].x){
          float t=(p.y-bank[i-1].x)/(bank[i].x-bank[i-1].x);
          vec2 sides=mix(bank[i-1].yz,bank[i].yz,t);
          if(p.x>sides.x+.32 && p.x<sides.y-.32)discard;
          break;
        }
      }
    }
    float progress=clamp((p.y-${stair.entry.toFixed(2)})/${(stair.landing-stair.entry).toFixed(2)},0.,1.);
    float glassTop=mix(seaLevel,${deckY.toFixed(2)},progress)+${stair.headroom};
    if(p.x>${stair.left} && p.x<${stair.right} && p.y>=${stair.entry.toFixed(2)} && p.y<=${stair.end} && pos.y<=glassTop)discard;
    vec2 n1=texture2D(detail,p*.209+vec2(-.012,.006)*clock).rg*2.-1.;
    vec2 n2=texture2D(detail,vec2(p.x*.79-p.y*.61,p.y*.79+p.x*.61)*.47+vec2(.019,.012)*clock).gr*2.-1.;
    vec2 slopes=waves(p).yz+n1*.105+n2*.059;
    vec3 N=normalize(vec3(-slopes.x,1.,-slopes.y));
    vec3 V=normalize(cameraPosition-pos);
    if(!gl_FrontFacing && cameraPosition.y<seaLevel){
      float distanceFade=exp(-length(pos-cameraPosition)*.039);
      float streak=.5+.5*dot(N,normalize(vec3(-.4,.27,.87)));
      float crest=smoothstep(.03,.18,slopes.x+.52*slopes.y);
      vec3 under=mix(scattered(-V),vec3(.15,.53,.56)*(streak+.48*crest),distanceFade);
      gl_FragColor=vec4(under*(.35+.65*daylight),1.);
      #include <colorspace_fragment>
      return;
    }
    float facing=clamp(dot(N,V),0.,1.), dist=length(cameraPosition-pos);
    vec3 refl=reflect(-V,N);
    refl.y=max(.012,refl.y);
    vec3 sky=mix(coast(refl),vec3(.31,.51,.64)*daylight,.17);
    float fresnel=.026+.974*pow(1.-facing,4.75);
    float haze=.064+.40*smoothstep(5.,37.,dist);
    float gloss=pow(max(0.,dot(refl,normalize(vec3(.54,.53,.68)))),190.);
    vec3 body=vec3(.014,.214,.21)*daylight;
    float opacity=fresnel+(1.-fresnel)*haze;
    vec3 rgb=(sky*fresnel+body*(1.-fresnel)*haze)/opacity+vec3(1.,.90,.69)*daylight*gloss*.68;
    // Use the same offshore view on either side of the water mesh's far edge.
    float offshoreMix=smoothstep(23.,58.,dist);
    gl_FragColor=vec4(mix(rgb,farSea(-V,clock),offshoreMix),mix(opacity,1.,offshoreMix));
    #include <colorspace_fragment>
  }`;
const bedFragment = scattering + `
  uniform float seaLevel;
  varying vec3 pos;
  uniform float clock;
  uniform sampler2D sand;
  uniform sampler2D detail;
  uniform vec3 daylight;
  void main(){
    vec2 p=pos.xz;
    if(p.y>=9. && ((p.x>4.09 && p.x<12.61 && p.y<14.65)||(p.x>3.01 && p.x<4.19 && p.y<13.73)))discard;
    vec3 grain=texture2D(sand,p*.25).rgb;
    vec3 grain2=texture2D(sand,vec2(p.y*.89+p.x*.45,p.x*.89-p.y*.45)*.095).rgb;
    float value=dot(grain*.74+grain2*.26,vec3(.29,.59,.12));
    vec3 bottom=vec3(.39,.47,.31)*(.51+value*1.60)+grain*.21;
    vec2 drift=texture2D(detail,p*.14+clock*.005).rg-.5;
    float light=texture2D(detail,p*.142+drift*.073+vec2(clock*.011,-clock*.007)).b;
    float fine=texture2D(detail,p*.247-drift*.07+vec2(-clock*.005,clock*.004)).b;
    float dist=length(pos-cameraPosition);
    float transmission=exp(-dist*.087);
    vec3 shallow=(bottom*vec3(.73,1.06,.95))*(.82+.45*light+.19*light*fine);
    vec3 color=mix(vec3(.009,.207,.196),shallow,transmission)*daylight;
    if(cameraPosition.y<seaLevel-.15){
      vec3 benthic=mix(scattered(normalize(pos-cameraPosition)),shallow*vec3(.48,.80,.81),exp(-dist*.091));
      color=benthic*(.35+.65*daylight);
    }
    gl_FragColor=vec4(color,1.);
    #include <colorspace_fragment>
  }`;

function grid(nx,nz,bed) {
  const vertices=[],indices=[];
  // Keep the original forward mesh and its stair detail. Continue from the
  // exact same row of vertices around both sides and behind the garden.
  const rearRows=Math.ceil(nz*.65);
  for(let j=-rearRows;j<=nz;j++)for(let i=0;i<=nx;i++){
    const u=2*i/nx-1, v=j<0?j/rearRows:j/nz;
    const x=5+85*(.19*u+.81*u*u*u), z=stair.entry+100*(.10*v+.90*v*Math.abs(v));
    const y=bed?bedHeight(x,z)-Math.min(6,Math.max(0,-v)*14):mainFloorY;
    vertices.push(x,y,z);
    if(i && j>-rearRows){const d=(j+rearRows)*(nx+1)+i,c=d-1,b=d-nx-1,a=b-1;indices.push(a,c,b,b,c,d);}
  }
  const g=new THREE.BufferGeometry();
  g.setAttribute('position',new THREE.Float32BufferAttribute(vertices,3));g.setIndex(indices);
  g.computeBoundingSphere();return g;
}

export function createLagoon(world) {
  const group=new THREE.Group();world.root.add(group);
  if(world.openSeaSurface)world.openSeaSurface.visible=false;
  const loader=new THREE.TextureLoader(),jobs=[];
  function image(name,tile,color){
    let settle; jobs.push(new Promise(done=>{settle=done;}));
    const tx=loader.load(new URL('./assets/balcony/'+name,import.meta.url).href,settle,undefined,()=>settle());
    tx.wrapS=THREE.RepeatWrapping;tx.wrapT=tile?THREE.RepeatWrapping:THREE.ClampToEdgeWrapping;
    if(color)tx.colorSpace=THREE.SRGBColorSpace;
    tx.anisotropy=4;return tx;
  }
  const U={clock:{value:0}, daylight:{value:new THREE.Color(1,1,1)},
    bank:{value:bankOutline},
    seaLevel:{value:mainFloorY},
    offshore:{value:image('offshore-horizon.webp',false,true)},
    islands:{value:image('island-shores.webp',false,true)},
    sand:{value:image('tidal-sand.webp',true,true)},detail:{value:image('ripples.png',true,false)}};
  U.offshore.value.wrapS=THREE.ClampToEdgeWrapping;
  const sky=new THREE.Mesh(new THREE.SphereGeometry(82,48,24),new THREE.ShaderMaterial({
    uniforms:U,vertexShader:vertex,side:THREE.BackSide,depthWrite:false,fragmentShader:environment+`
    uniform float clock;
    uniform float seaLevel;
    varying vec3 pos;
    void main(){
      vec3 direction=normalize(pos-cameraPosition);
      vec3 distanceColor=farSea(direction,clock);
      if(cameraPosition.y<seaLevel-.15){
        
        distanceColor=scattered(direction)*(.35+.65*daylight);
      }
      gl_FragColor=vec4(distanceColor,1.);
      #include <colorspace_fragment>
    }`}));
  sky.position.set(5,mainFloorY,stair.entry);sky.renderOrder=-80;group.add(sky);
  const bed=new THREE.Mesh(grid(48,48,true),new THREE.ShaderMaterial({uniforms:U,vertexShader:vertex,fragmentShader:bedFragment}));
  const surface=new THREE.Mesh(grid(120,86,false),new THREE.ShaderMaterial({uniforms:U,vertexShader:surfaceVertex,
    fragmentShader:surfaceFragment,transparent:true,depthWrite:false,side:THREE.DoubleSide,forceSinglePass:true}));
  surface.renderOrder=-3;group.add(bed,surface);
  addReefBed(group,U);
  addKelp(group,U);addCanopy(group,U);addWaterColumn(group,U);
  const swim=createSchool(group,U),pass=createVisitors(group,U);
  const offshore=buildOffshore(group,U.daylight.value);
  let origin;
  return {
    ready:Promise.all(jobs),
    hour(h){
      if(!Number.isFinite(h))return;
      const sun=Math.cos((h-12.5)*Math.PI/12);
      const level=THREE.MathUtils.smoothstep(sun,-.23,.35), dusk=1-Math.abs(2*level-1);
      U.daylight.value.setRGB(.095+.905*level+.16*dusk,.17+.83*level,.26+.74*level-.12*dusk);
    },
    frame(ms,cameraPosition){
      const epoch=ms>1e11?ms:performance.timeOrigin+ms;
      // Keep oscillator inputs small without jumping at midnight in an open tab.
      if(origin===undefined)origin=Math.floor(epoch/86400000)*86400;
      const t=epoch/1000-origin;
      U.clock.value=t;swim(t);pass(t);
      offshore(epoch / 1000, cameraPosition?.y >= mainFloorY);
    }
  };
}
