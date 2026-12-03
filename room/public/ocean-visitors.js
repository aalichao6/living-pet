import * as THREE from './vendor/three.module.js';

// Model space is nose-forward (+X). The two species have different caudal
// anatomy and swimming strokes. The flippers use closed, tapered foil sections.
function animalGeometry(whale){
  const xyz=[],colors=[],indices=[],dark=new THREE.Color(whale?0x29414c:0x596c70),
    side=new THREE.Color(whale?0x586469:0x8c9690), pale=new THREE.Color(whale?0xd2d8cb:0xdbe0cf);
  function vertex(x,y,z,c){xyz.push(x,y,z);colors.push(c.r,c.g,c.b);return xyz.length/3-1;}
  const rings=whale?
    [[-.46,.008,.018,.013],[-.40,.009,.031,.024],[-.33,.014,.047,.031],[-.23,.014,.073,.063],[-.12,.009,.09,.081],[.03,.004,.102,.093],[.17,0,.104,.094],[.27,-.003,.097,.091],[.36,-.009,.079,.081],[.43,-.001,.053,.067],[.48,.008,.030,.047],[.505,.012,.010,.019],[.512,.012,.002,.002]]:
    [[-.43,.027,.019,.015],[-.37,.018,.028,.021],[-.26,.006,.043,.035],[-.11,0,.070,.052],[.06,0,.083,.067],[.20,.001,.079,.060],[.33,.005,.061,.046],[.43,.002,.032,.034],[.51,0,.003,.005]];
  const sections=40;
  for(let j=0;j<rings.length;j++){
    const [x,cy,h,w]=rings[j];
    for(let i=0;i<sections;i++){
      const a=i*2*Math.PI/sections,ay=Math.cos(a),az=Math.sin(a);
      const belly=THREE.MathUtils.smoothstep(-ay,.06,.78);
      const c=side.clone().lerp(dark,Math.max(0,ay)).lerp(pale,belly);
      if(whale&&x>-.05&&ay<-.18)c.multiplyScalar(.85+.15*Math.cos(a*56+x*7));
      vertex(x,cy+h*ay,w*az,c);
      if(j){const id=j*sections+i,k=j*sections+(i+1)%sections;
        indices.push(id-sections,k-sections,id,id,k-sections,k);}
    }
  }
  function foil(points,axis,top,under){
    const n=10,base=xyz.length/3;
    for(let j=0;j<points.length;j++){
      const [x,y,z,chord,thick]=points[j];
      for(let i=0;i<n;i++){
        const a=i*2*Math.PI/n, u=Math.cos(a)*chord,v=Math.sin(a)*thick;
        vertex(x+u,y+(axis==='flat'?v:0),z+(axis==='vertical'?v:0),Math.sin(a)>.05?top:under);
        if(j){const id=base+j*n+i,k=base+j*n+(i+1)%n;indices.push(id-n,k-n,id,id,k-n,k);}
      }
    }
  }
  function eye(x,y,z,r){
    const base=xyz.length/3,black=new THREE.Color(0x0d2025);
    vertex(x,y,z,black);
    for(let i=0;i<14;i++)vertex(x+r*Math.cos(i*Math.PI/7),y+r*Math.sin(i*Math.PI/7),z,black);
    for(let i=0;i<14;i++)indices.push(base,base+1+i,base+1+(i+1)%14);
  }
  for(const sign of [-1,1]){
    if(whale){
      foil([[.15,-.027,sign*.065,.043,.014],[.107,-.064,sign*.112,.041,.012],[.044,-.106,sign*.19,.034,.009],[-.04,-.138,sign*.272,.024,.005],[-.098,-.143,sign*.314,.002,.001]],'flat',side,pale);
      foil([[-.42,.012,0,.028,.016],[-.432,.010,sign*.055,.046,.012],[-.457,.005,sign*.117,.047,.010],[-.485,.012,sign*.175,.028,.007],[-.507,.02,sign*.202,.002,.001]],'flat',dark,side);
      eye(.237,.003,sign*.094,.006);
      // Rounded tubercles along the margins of the broad rostrum.
      for(let k=0;k<6;k++){
        const x=.318+.031*k,y=.052-.005*k,z=sign*(.063-.005*k),v=xyz.length/3;
        vertex(x,y+.006,z,side);
        for(let j=0;j<8;j++)vertex(x+.009*Math.cos(j*Math.PI/4),y,z+.007*Math.sin(j*Math.PI/4),side);
        for(let j=0;j<8;j++)indices.push(v,v+1+j,v+1+(j+1)%8);
      }
    }else{
      foil([[.125,-.022,sign*.045,.053,.009],[.068,-.045,sign*.119,.052,.006],[-.045,-.06,sign*.208,.004,.001]],'flat',side,pale);
      foil([[-.17,-.024,sign*.032,.032,.005],[-.235,-.045,sign*.076,.003,.001]],'flat',dark,side);
      eye(.33,.019,sign*.044,.009);
    }
  }
  if(whale)foil([[-.13,.078,0,.064,.015],[-.151,.098,0,.037,.012],[-.18,.122,0,.007,.004]],'vertical',dark,dark);
  else{
    foil([[.008,.065,0,.083,.014],[-.022,.122,0,.054,.011],[-.061,.203,0,.002,.001]],'vertical',dark,side);
    foil([[-.285,.042,0,.032,.007],[-.309,.077,0,.004,.001]],'vertical',dark,side);
    foil([[-.385,.014,0,.028,.009],[-.428,.096,0,.029,.007],[-.51,.207,0,.003,.001]],'vertical',dark,side);
    foil([[-.39,.019,0,.024,.008],[-.423,-.039,0,.026,.006],[-.47,-.093,0,.002,.001]],'vertical',side,side);
  }
  const geom=new THREE.BufferGeometry();
  geom.setAttribute('position',new THREE.Float32BufferAttribute(xyz,3));geom.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
  geom.setIndex(indices);geom.computeVertexNormals();return geom;
}

export function createVisitors(group,U){
  const bodies=[animalGeometry(true),animalGeometry(false)];
  const routes=[
    {whale:true, length:8.7,depth:-2.45,z:29.5,rx:8.6,rz:2.9,speed:.083,offset:.68},
    {length:3.1,depth:-3.25,z:21.1,rx:6.8,rz:1.7,speed:-.175,offset:2.7},
    {length:2.45,depth:-4.1,z:23.8,rx:6.3,rz:1.6,speed:.152,offset:.4}
  ];
  for(const r of routes){
    const mat=new THREE.ShaderMaterial({uniforms:{...U,mammal:{value:r.whale?1:0},phase:{value:r.offset}},side:THREE.DoubleSide,vertexColors:true,vertexShader:`
      uniform float clock,mammal,phase;
      varying vec3 skin;varying vec3 nw;varying vec3 pw;varying vec3 body;
      void main(){
        vec3 p=position;body=p;
        float flex=smoothstep(.015,.5,-p.x);
        float stroke=sin(clock*mix(2.75,1.42,mammal)+p.x*7.+phase);
        p.y+=mammal*flex*stroke*.062;
        p.z+=(1.-mammal)*flex*stroke*.082;
        vec4 w=modelMatrix*vec4(p,1.);pw=w.xyz;skin=color;
        nw=normalize(mat3(modelMatrix)*normal);
        gl_Position=projectionMatrix*viewMatrix*w;
      }`,fragmentShader:`
      uniform float mammal,clock;uniform vec3 daylight;uniform sampler2D detail;
      varying vec3 skin;varying vec3 nw;varying vec3 pw;varying vec3 body;
      void main(){
        vec3 n=normalize(nw);
        float glint=texture2D(detail,pw.xz*.13+vec2(clock*.003,-clock*.005)).b;
        float flank=smoothstep(.018,.045,abs(body.z));
        float mouth=body.y+.018-.09*(body.x-.29)*(body.x-.29);
        float jaw=(1.-smoothstep(.001,.005,abs(mouth)))*smoothstep(.19,.28,body.x)*flank;
        float gills=(1.-mammal)*smoothstep(.13,.15,body.x)*(1.-smoothstep(.24,.25,body.x))*(1.-smoothstep(.025,.052,abs(body.y)))*pow(.5+.5*cos(284.*(body.x+body.y*.14)),7.);
        float pores=texture2D(detail,body.xy*vec2(9.,16.)+body.z*.44).g;
        float throat=mammal*smoothstep(.01,.17,body.x)*smoothstep(.0,.052,-body.y);
        float grooves=pow(.5+.5*cos(atan(body.z,-body.y)*41.+body.x*4.),6.);
        vec3 col=skin*(.60+.58*max(0.,dot(n,normalize(vec3(-.3,.83,-.43))))+.12*glint)*vec3(.78,1.,1.02)*(1.-.52*jaw-.30*gills-.18*throat*grooves)*(.93+.14*pores);
        col=mix(vec3(.012,.17,.205),col,exp(-length(pw-cameraPosition)*.032));
        gl_FragColor=vec4(col*(.35+.65*daylight),1.);
        #include <colorspace_fragment>
      }`});
    r.mesh=new THREE.Mesh(bodies[r.whale?0:1],mat);r.mesh.scale.setScalar(r.length);group.add(r.mesh);
  }
  return function move(t){
    for(const r of routes){
      const a=t*r.speed+r.offset;
      r.mesh.position.set(8.2+r.rx*Math.sin(a),r.depth+.21*Math.sin(a*2),r.z+r.rz*Math.cos(a));
      const dx=r.rx*Math.cos(a)*r.speed,dz=-r.rz*Math.sin(a)*r.speed;
      r.mesh.rotation.set(.09*Math.sin(a),Math.atan2(-dz,dx),.035*Math.cos(a*2),'YXZ');
    }
  };
}
