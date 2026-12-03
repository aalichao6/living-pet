import * as THREE from './vendor/three.module.js';
import {bedHeight} from './reef-bed.js';

// Blades grow out of the reef on either side of the window, leaving the
// centre of the channel open. Phase depends on the holdfast, not on the viewer.
export function addKelp(group,U){
  const xyz=[],col=[],indices=[],weights=[];
  const gardens=[[4.2,17.1,1.65],[12.9,17.8,2.3],[2.7,20.2,2.7],[15.1,21.5,2.8],[7.2,21.7,.83],[9,25,1.2],[1.1,27,3.2],[18.2,26.1,3.5]];
  let seed=117;const rand=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;};
  for(const [cx,cz,height] of gardens)for(let blade=0;blade<29;blade++){
    const a=rand()*Math.PI*2,r=Math.sqrt(rand())*.98,x=cx+Math.cos(a)*r,z=cz+Math.sin(a)*r;
    const y=bedHeight(x,z)-.08,h=height*(.43+.64*rand()),width=.06+.10*rand(),phase=rand()*6,base=xyz.length/3;
    for(let j=0;j<=16;j++){
      const f=j/16, w=width*(.08+Math.pow(Math.sin(f*Math.PI),.75));
      const dx=Math.sin(f*5+phase)*f*.14+Math.cos(a)*f*f*.40,dz=Math.cos(phase+f*4)*f*.13;
      for(let side=-1;side<=1;side+=2){
        xyz.push(x+dx+w*side*Math.cos(phase+f*3),y+h*f,z+dz+w*side*Math.sin(phase+f*3));
        weights.push(f,phase);const c=new THREE.Color().setRGB(.026+.025*f,.104+.113*f+(side+1)*.016,.075+.052*f);
        col.push(c.r,c.g,c.b);
      }
      if(j){const k=base+j*2;indices.push(k-2,k-1,k,k,k-1,k+1);}
    }
  }
  const geo=new THREE.BufferGeometry();geo.setIndex(indices);geo.setAttribute('position',new THREE.Float32BufferAttribute(xyz,3));geo.setAttribute('color',new THREE.Float32BufferAttribute(col,3));geo.setAttribute('blade',new THREE.Float32BufferAttribute(weights,2));
  const mat=new THREE.ShaderMaterial({uniforms:U,vertexColors:true,side:THREE.DoubleSide,vertexShader:`
    attribute vec2 blade;uniform float clock;varying vec3 tint;varying float dist;
    void main(){
      vec3 p=position;p.x+=blade.x*blade.x*(.18*sin(clock*.74+p.z*.65+blade.y*.45)+.09*sin(clock*.38+p.y*2.));
      vec4 w=modelMatrix*vec4(p,1.);dist=length(w.xyz-cameraPosition);tint=color;
      gl_Position=projectionMatrix*viewMatrix*w;
    }`,fragmentShader:`
    varying vec3 tint;varying float dist;uniform vec3 daylight;
    void main(){gl_FragColor=vec4(mix(vec3(.013,.17,.22),tint,exp(-dist*.041))*(.35+.65*daylight),1.);
      #include <colorspace_fragment>
    }`});
  group.add(new THREE.Mesh(geo,mat));
}
