import {ledges} from './deep-light.js';
import * as THREE from './vendor/three.module.js';

export function bedHeight(x,z) {
  return ledges(x,z)-5.9/(1+Math.exp(-(z-14)*.48))-.84-3.3*(1-Math.exp(-Math.max(0,z-9)*.047))+.09*Math.sin(x*.74+z*.42)+.07*Math.cos(z*.57-x*.41);
}

// Low, weathered outcrops give the changing light and passing fish a fixed scale.
export function addReefBed(parent,uniforms) {
  const rock=new THREE.IcosahedronGeometry(1,2);
  const attr=rock.attributes.position;
  for(let i=0;i<attr.count;i++){
    const x=attr.getX(i),y=attr.getY(i),z=attr.getZ(i);
    const r=1+.10*Math.sin(4*x+z)*Math.sin(6*z-y)+.07*Math.cos(5*y+3*x);
    attr.setXYZ(i,x*r,y*r+.11*x,z*r);
  }
  rock.computeVertexNormals();
  const material=new THREE.ShaderMaterial({uniforms,vertexShader:`
    varying vec3 pos;varying float face;
    void main(){
      vec4 w=modelMatrix*instanceMatrix*vec4(position,1.);
      pos=w.xyz;face=.47+.53*max(0.,dot(normalize(mat3(instanceMatrix)*normal),normalize(vec3(.42,.82,.36))));
      gl_Position=projectionMatrix*viewMatrix*w;
    }`,fragmentShader:`
    uniform sampler2D sand;uniform sampler2D detail;uniform vec3 daylight;uniform float clock;
    varying vec3 pos;varying float face;
    void main(){
      vec2 uv=pos.xz+pos.y*vec2(.57,.31);
      vec3 grain=texture2D(sand,uv*.65).rgb;
      float algae=smoothstep(.29,.57,texture2D(sand,uv*.18).g);
      vec3 base=mix(vec3(.16,.17,.123),vec3(.065,.116,.08),algae)*(.47+grain*.98);
      vec2 drift=texture2D(detail,uv*.14+clock*.005).rg-.5;
      float caustic=texture2D(detail,uv*.142+drift*.073+vec2(clock*.011,-clock*.007)).b;
      vec3 col=mix(vec3(.012,.148,.142),base*(face+.34*caustic),exp(-length(pos-cameraPosition)*.064));
      gl_FragColor=vec4(col*daylight,1.);
      #include <colorspace_fragment>
    }`});
  // The only rocks above the water are small outcrops along the house.
  const outcrops=[
    [.24,9.64,.52,.43,.39,.5], [.88,9.97,.36,.33,.29,1.4], [-.33,9.87,.31,.27,.25,2.3],
    [12.81,9.87,.56,.45,.42,-.4], [13.36,10.13,.35,.33,.29,1.0], [12.54,10.35,.27,.29,.23,2.2],
  ];
  const mesh=new THREE.InstancedMesh(rock,material,outcrops.length);
  const stone=new THREE.Object3D();
  outcrops.forEach(([x,z,w,h,d,yaw],index)=>{
    stone.position.set(x,-h*.68,z);
    stone.rotation.set(.08,yaw,-.05);
    stone.scale.set(w,h,d);
    stone.updateMatrix();
    mesh.setMatrixAt(index,stone.matrix);
  });
  parent.add(mesh);
}
