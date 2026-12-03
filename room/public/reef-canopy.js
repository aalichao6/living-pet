import * as THREE from './vendor/three.module.js';
import {bedHeight} from './reef-bed.js';

// A cap of sand and low rock above the gallery joins the reef. From below the
// gallery ceiling remains a ceiling, while the balcony looks down at sea floor.
export function addCanopy(group,U){
  const xyz=[],idx=[],nx=94,nz=62;
  const bounds=[3.97,12.75,8.97,14.78];
  for(let j=0;j<=nz;j++)for(let i=0;i<=nx;i++){
    const x=1.3+i/nx*14.6,z=8.96+j/nz*8.4;
    const dx=Math.max(0,bounds[0]-x,x-bounds[1]),dz=Math.max(0,bounds[2]-z,z-bounds[3]);
    const r=Math.hypot(dx,dz),coast=.16*Math.sin(x*1.75+z*.63)+.06*Math.cos(z*3.8+x);
    const f=THREE.MathUtils.smoothstep(r+coast,.12,1.62);
    const grain=.045*Math.sin(x*2.14+z*.37)*Math.cos(z*1.34);
    const y=THREE.MathUtils.lerp(-.39+grain,bedHeight(x,z)-.23,f);
    xyz.push(x,y,z);
    if(i&&j){const d=j*(nx+1)+i,c=d-1,a=c-nx-1,b=a+1;idx.push(a,c,b,b,c,d);}
  }
  const meshData=new THREE.BufferGeometry();meshData.setIndex(idx);meshData.setAttribute('position',new THREE.Float32BufferAttribute(xyz,3));
  const material=new THREE.ShaderMaterial({uniforms:U,vertexShader:`
    varying vec3 w;
    void main(){w=(modelMatrix*vec4(position,1.)).xyz;gl_Position=projectionMatrix*viewMatrix*vec4(w,1.);}
  `,fragmentShader:`
    uniform float clock;uniform sampler2D sand,detail;uniform vec3 daylight;varying vec3 w;
    void main(){
      // The entry hatch is dry; the viewing face is open to the water.
      if((w.x>3.0&&w.x<4.21&&w.z<13.7)||(cameraPosition.y<-.48&&cameraPosition.z<14.64&&w.z>14.48))discard;
      vec2 p=w.xz;
      vec3 grain=texture2D(sand,p*.29).rgb;
      vec3 coarse=texture2D(sand,vec2(p.y*.89+p.x*.45,p.x*.89-p.y*.45)*.095).rgb;
      float l=dot(grain*.71+coarse*.29,vec3(.29,.59,.12));
      vec2 drift=texture2D(detail,p*.14+clock*.005).rg-.5;
      float ripple=texture2D(detail,p*.142+drift*.073+vec2(clock*.011,-clock*.007)).b;
      vec3 bottom=(vec3(.39,.47,.31)*(.51+l*1.65)+grain*.23)*vec3(.73,1.06,.95)*(.79+.53*ripple);
      vec3 col=mix(vec3(.009,.207,.196),bottom,exp(-distance(cameraPosition,w)*.075));
      gl_FragColor=vec4(col*daylight,1.);
      #include <colorspace_fragment>
    }`});
  group.add(new THREE.Mesh(meshData,material));
}
