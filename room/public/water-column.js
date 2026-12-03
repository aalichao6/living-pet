import * as THREE from './vendor/three.module.js';

// Sunbeams are sampled along the actual sightline leaving the window. There
// are no screen-fixed bands when the viewer turns away from the glass.
export function addWaterColumn(group,U){
  const pane=new THREE.PlaneGeometry(8.38,3.5);
  const m=new THREE.ShaderMaterial({uniforms:U,transparent:true,depthWrite:false,side:THREE.DoubleSide,vertexShader:`
    varying vec3 w;void main(){w=(modelMatrix*vec4(position,1.)).xyz;gl_Position=projectionMatrix*viewMatrix*vec4(w,1.);}
  `,fragmentShader:`
    uniform float clock;uniform sampler2D detail;uniform vec3 daylight;varying vec3 w;
    void main(){
      if(cameraPosition.y>-.45||cameraPosition.z>w.z)discard;
      vec3 ray=normalize(w-cameraPosition);float total=0.;
      for(int i=0;i<9;i++){
        float d=.45+float(i)*1.60;
        vec3 p=w+ray*d;
        vec2 uv=(p.xz-vec2(.6,.29)*p.y)*vec2(.032,.051)+vec2(clock*.0009,clock*.0004);
        float a=texture2D(detail,uv).r;
        total+=smoothstep(.50,.71,a)*exp(-.09*d)*smoothstep(-8.,.4,p.y);
      }
      gl_FragColor=vec4(vec3(.65,.89,.83),min(.17,total*.064)*(.26+.74*daylight.g));
    }`});
  const fog=new THREE.Mesh(pane,m);fog.position.set(8.345,-2.28,14.70);fog.renderOrder=-1;group.add(fog);
  const geo=new THREE.BufferGeometry(),coords=[];
  let seed=23;const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;};
  for(let i=0;i<470;i++)coords.push(1+random()*16,-.1-random()*7.5,14.9+random()*18);
  geo.setAttribute('position',new THREE.Float32BufferAttribute(coords,3));
  const specks=new THREE.ShaderMaterial({uniforms:U,transparent:true,depthWrite:false,vertexShader:`
    uniform float clock;varying float fade;
    void main(){vec3 p=position;p.x+=.21*sin(clock*.36+p.z);p.y+=.11*sin(clock*.61+p.x);
      vec4 v=modelViewMatrix*vec4(p,1.);gl_Position=projectionMatrix*v;gl_PointSize=clamp(10./-v.z,.7,2.1);
      fade=cameraPosition.y<-.45?.30*exp(-distance(cameraPosition,p)*.078):0.;
    }`,fragmentShader:`varying float fade;
      void main(){float r=length(2.*gl_PointCoord-1.);gl_FragColor=vec4(.78,.93,.92,fade*(1.-smoothstep(.2,1.,r)));}`});
  const pts=new THREE.Points(geo,specks);pts.renderOrder=-2;group.add(pts);
}
