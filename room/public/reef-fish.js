import {shelfGL} from './deep-light.js';
import * as THREE from './vendor/three.module.js';

// The nose is +X. One small mesh contains flank, fins and eyes, so the school
// needs one draw call and every tail can bend without updating its geometry.
function fishGeometry() {
  const positions=[],colors=[],indices=[];
  function vertex(x,y,z,color) {
    positions.push(x,y,z);
    const c=new THREE.Color(color);
    colors.push(c.r,c.g,c.b);
    return colors.length/3-1;
  }
  const rings=[[-.39,.035,.026],[-.30,.083,.055],[-.17,.156,.089],
    [.02,.188,.107],[.19,.153,.096],[.32,.103,.068],[.395,.043,.035],[.417,.012,.011]];
  const steps=20;
  const sides=rings.map(([x,h,w])=>Array.from({length:steps},(_,j)=>{
    const a=j*2*Math.PI/steps, y=Math.cos(a);
    const color=new THREE.Color(0xc2d9c9).lerp(new THREE.Color(0x649b92),Math.max(0,.3+y*.62));
    if(y>.46)color.lerp(new THREE.Color(0x27595b),(y-.46)/.54);
    if(y<-.2)color.lerp(new THREE.Color(0xdce7cf),(-y-.2)*.9);
    return vertex(x,h*y,w*Math.sin(a),color);
  }));
  for(let i=1;i<rings.length;i++)for(let j=0;j<steps;j++){
    const k=(j+1)%steps, a=sides[i-1],b=sides[i];
    indices.push(a[j],a[k],b[j],b[j],a[k],b[k]);
  }
  function fan(center,outline,root,edge) {
    const c=vertex(...center,root), pts=outline.map((p,i)=>vertex(...p,i%2?edge:root));
    for(let i=1;i<pts.length;i++)indices.push(c,pts[i-1],pts[i]);
  }
  fan([-.33,0,0],[[-.39,.035,0],[-.56,.144,.01],[-.52,.058,.006],[-.465,.004,0],[-.52,-.065,.005],[-.555,-.131,0],[-.39,-.034,0]],0x5a9184,0x94ad88);
  fan([0,.14,0],[[.21,.129,0],[.12,.235,0],[.075,.214,0],[-.07,.198,0],[-.23,.139,0],[-.32,.072,0]],0x789d88,0x456c64);
  fan([-.05,-.11,0],[[-.30,-.067,0],[-.22,-.13,0],[-.09,-.191,0],[.13,-.14,0]],0x7b9a89,0xaab893);
  for(const sign of [-1,1]){
    fan([.11,-.015,sign*.104],[[.13,.03,sign*.101],[-.02,-.025,sign*.145],[-.10,-.09,sign*.135],[.072,-.055,sign*.103]],0x789a8d,0xb7c29f);
    for(const [radius,z,c] of [[.031,.087,0xb9bc8c],[.023,.09,0x132e35],[.007,.093,0xe9edda]]){
      const xx=.258+(radius<.01?.005:0), yy=.053+(radius<.01?.007:0);
      const center=vertex(xx,yy,sign*z,c);
      const circle=Array.from({length:12},(_,i)=>vertex(xx+radius*Math.cos(i*Math.PI/6),yy+radius*Math.sin(i*Math.PI/6),sign*z,c));
      for(let i=0;i<circle.length;i++)indices.push(center,circle[i],circle[(i+1)%12]);
    }
  }
  const g=new THREE.BufferGeometry();
  g.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));
  g.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
  g.setIndex(indices);g.computeVertexNormals();return g;
}

export function createSchool(parent,uniforms){
  const material=new THREE.ShaderMaterial({
    uniforms,side:THREE.DoubleSide,vertexColors:true,
    vertexShader:`
      uniform float clock;
      varying vec3 tint; varying vec3 flank; varying vec3 wpos;
      void main(){
        vec3 p=position;
        float phase=instanceMatrix[3].x*1.2+instanceMatrix[3].z*.7;
        float flex=smoothstep(-.02,.56,-p.x);
        p.z+=sin(clock*8.4+p.x*8.+phase)*flex*.09;
        flank=position;
        tint=color*instanceColor*(.85+.15*abs(normal.z));
        vec4 world=modelMatrix*instanceMatrix*vec4(p,1.);
        vec2 q=world.xz;
        // Apparent displacement from the short surface waves, deeper fish shift more.
        world.x+=.018*sin(dot(q,vec2(2.04,.60))-clock*1.71);
        world.y+=.012*sin(dot(q,vec2(.77,.91))-clock*1.04);
        wpos=world.xyz;
        gl_Position=projectionMatrix*viewMatrix*world;
      }`,
    fragmentShader:`
      uniform vec3 daylight;
      uniform float clock;uniform sampler2D detail;
      varying vec3 tint; varying vec3 flank; varying vec3 wpos;
      void main(){
        float side=smoothstep(.052,.094,abs(flank.z));
        float g=(flank.x-(.179+flank.y*.26-2.1*flank.y*flank.y))/.010;
        float stripe=(flank.y-.031-.028*cos(flank.x*6.))/.012;
        float gill=exp(-g*g),line=exp(-stripe*stripe);
        float light=texture2D(detail,wpos.xz*.142+vec2(clock*.011,-clock*.007)).b;
        vec3 col=tint*(.72+.21*light)*(1.-.23*gill*side)*(1.-.11*line*side);
        gl_FragColor=vec4((col+vec3(.009,.033,.031))*daylight,1.);
        #include <colorspace_fragment>
      }`});
  const data=Array.from({length:26},(_,i)=>{
    const a=i*2.39996, h=(i+.5)/26*2-1,r=Math.sqrt(1-h*h), seed=i*1.71;
    return {seed,along:1.13*r*Math.cos(a),across:.49*r*Math.sin(a),up:.44*h,size:.33+.10*(.5+.5*Math.sin(seed))};
  });
  const mesh=new THREE.InstancedMesh(fishGeometry(),material,data.length);
  mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  mesh.frustumCulled=false;
  data.forEach((fish,i)=>mesh.setColorAt(i,new THREE.Color(i%5===0?0xe8ddb7:0xb9e4de)));
  parent.add(mesh);
  const shadowMaterial=new THREE.ShaderMaterial({
    transparent:true,depthWrite:false,side:THREE.DoubleSide,
    vertexShader:`
      ${shelfGL}
      varying vec2 footprint;
      void main(){
        footprint=uv*2.-1.;
        vec4 w=modelMatrix*instanceMatrix*vec4(position.x,0.,position.y,1.);
        w.y=shelf(w.xz)-5.9/(1.+exp(-(w.z-14.)*.48))-.84-3.3*(1.-exp(-max(0.,w.z-9.)*.047))+.09*sin(w.x*.74+w.z*.42)+.07*cos(w.z*.57-w.x*.41)+.025;
        gl_Position=projectionMatrix*viewMatrix*w;
      }`,
    fragmentShader:`
      varying vec2 footprint;
      void main(){gl_FragColor=vec4(.037,.15,.14,.20*(1.-smoothstep(.10,1.,dot(footprint,footprint))));}`
  });
  const shadows=new THREE.InstancedMesh(new THREE.PlaneGeometry(1.10,.30),shadowMaterial,data.length);
  shadows.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  shadows.frustumCulled=false;shadows.renderOrder=-5;parent.add(shadows);
  const pose=new THREE.Object3D();
  return function update(t){
    data.forEach(({along,across,up,seed,size},j)=>{
      const a=t*.191+along*.16, dx=3.35*Math.cos(a), dz=-.92*Math.sin(a);
      const length=Math.hypot(dx,dz);
      const x=8.30+3.35*Math.sin(a)+along*dx/length-across*dz/length;
      const z=17.75+.92*Math.cos(a)+along*dz/length+across*dx/length;
      const y=-2.04+up+.56*Math.sin(a+.3)+.045*Math.sin(t*.91+seed);
      pose.position.set(x,y,z);
      pose.rotation.set(.07*Math.sin(a+seed),Math.atan2(-dz,dx),.05*Math.cos(a*2+seed),'YXZ');
      pose.scale.setScalar(size);pose.updateMatrix();mesh.setMatrixAt(j,pose.matrix);
      pose.position.set(x-.21,0,z-.16);pose.rotation.set(0,Math.atan2(-dz,dx),0);
      pose.updateMatrix();shadows.setMatrixAt(j,pose.matrix);
    });
    mesh.instanceMatrix.needsUpdate=true;
    shadows.instanceMatrix.needsUpdate=true;
  };
}
