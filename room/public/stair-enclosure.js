import * as THREE from './vendor/three.module.js';
import {stair,stairFloorY} from './lower-layout.js';

// Both openings connect to dry rooms. The sea meets only the outer shell.
export function encloseStair(group,box,beam,steel,bronze){
  const {left,right,entry,landing,end,headroom}=stair;
  const middle=(left+right)/2, width=right-left;
  const portalStart=12.30, portalEnd=13.53;
  const roof=z=>stairFloorY(z)+headroom;
  const base=z=>stairFloorY(z)-.24;
  const glass=new THREE.MeshPhongMaterial({
    color:0xa4dfe4,specular:0xe6ffff,shininess:95,transparent:true,opacity:.29,
    depthWrite:false,side:THREE.DoubleSide
  });
  const overhead=glass.clone();
  overhead.color.setHex(0x88cdd7);overhead.opacity=.38;
  function sheet(name,a,b,c,d,material){
    const geometry=new THREE.BufferGeometry();
    geometry.setAttribute('position',new THREE.Float32BufferAttribute([...a,...b,...c,...d],3));
    geometry.setIndex([0,1,2,0,2,3]);geometry.computeVertexNormals();
    const mesh=new THREE.Mesh(geometry,material);mesh.name=name;group.add(mesh);
    return mesh;
  }
  function side(x,start,finish,bottom){
    sheet('stair-side-glass',[x,bottom(start),start],[x,bottom(finish),finish],
          [x,roof(finish),finish],[x,roof(start),start],glass);
  }
  // The right wall joins the observation hall. Keep its side entrance clear
  // and glaze the triangle between the horizontal lintel and the sloping roof.
  side(left,entry,landing,base);side(left,landing,end,base);
  side(right,entry,portalStart,base);
  side(right,portalStart,landing,()=>roof(landing));
  side(right,portalEnd,end,base);
  const backing=steel.clone();backing.side=THREE.DoubleSide;
  // Seal beneath the side doorway where the last few steps are still above
  // the hall floor. Its lower edge overlaps the hall slab.
  for(const [a,b] of [[portalStart,landing],[landing,portalEnd]]){
    const bottom=base(landing);
    sheet('stair-door-sill',[right,bottom,a],[right,bottom,b],
          [right,stairFloorY(b),b],[right,stairFloorY(a),a],backing);
  }
  for(const [a,b] of [[entry,landing],[landing,end]]){
    sheet('stair-glass-roof',[left,roof(a),a],[left,roof(b),b],
          [right,roof(b),b],[right,roof(a),a],overhead);
    sheet('stair-undertray',[left,base(a),a],[left,base(b),b],
          [right,base(b),b],[right,base(a),a],backing);
    for(const x of [left,right]){
      beam([x,roof(a),a],[x,roof(b),b],.042,steel);
      beam([x,base(a),a],[x,base(b),b],.035,steel);
    }
  }
  sheet('stair-end-glass',[left,base(end),end],[right,base(end),end],
        [right,roof(end),end],[left,roof(end),end],glass);
  for(const z of [entry,entry+(landing-entry)/3,entry+2*(landing-entry)/3,landing,end]){
    box(middle,roof(z),z,width+.046,.043,.046,steel);
    for(const x of [left,right]){
      if(x===right && z>=portalStart && z<=portalEnd)continue;
      box(x,(roof(z)+base(z))/2,z,.036,roof(z)-base(z),.04,steel);
    }
  }
  // A dry threshold, sliding glazed leaf and permanent transom at the balcony.
  const doorHeight=2.12, doorDepth=entry-.022;
  box(middle,-.146,entry,width+.03,.308,.07,steel);
  box(middle,doorHeight,entry,width+.04,.049,.08,bronze);
  sheet('stair-transom',[left,doorHeight,entry],[right,doorHeight,entry],
        [right,roof(entry),entry],[left,roof(entry),entry],glass);
  const door=new THREE.Group();door.name='stair-entry-door';group.add(door);
  door.add(sheet('stair-door-glass',[left,.008,doorDepth],[right,.008,doorDepth],
                 [right,doorHeight,doorDepth],[left,doorHeight,doorDepth],glass));
  for(const x of [left+.014,right-.014])door.add(box(x,doorHeight/2,doorDepth,.029,doorHeight,.038,bronze));
  for(const y of [.03,doorHeight-.022])door.add(box(middle,y,doorDepth,width,.039,.04,bronze));
  door.add(box(right-.095,1.01,doorDepth-.029,.022,.24,.044,bronze));
  let lastTime;
  return function updateDoor(ms,her,eye){
    const atEntry=(x,y,z)=>Math.abs(x-middle)<.82 && Math.abs(z-entry)<1.13 && y>-.70 && y<2.25;
    const actorNear=her?.pos && atEntry(her.pos[0],her.elev||0,her.pos[1]);
    const viewerNear=eye && atEntry(eye.x,eye.y,eye.z);
    const target=actorNear||viewerNear?-(width+.05):0;
    const dt=lastTime===undefined?Infinity:Math.max(0,(ms-lastTime)/1000);
    door.position.x=THREE.MathUtils.damp(door.position.x,target,11,dt);
    lastTime=ms;
  };
}
