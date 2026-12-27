import {isMeal} from './deli-menu.js';
import {buildDeli} from './deli-world.js';
import {serving,boardDefaults,mealDefaults} from './bakery-goods.js';
import {furniture as F} from './home-layout.js';
import {buildObservationHall} from './observation-hall.js';
import * as THREE from './vendor/three.module.js';

import {eyeY} from './sight.js';
import {createLagoon} from './lagoon.js';
import {buildSideLandscape} from './side-landscape.js';
import {buildBakery} from './bakery-world.js';
import {buildChristmasGifts} from './christmas-gifts.js?v=20261225';

// Furniture attaches to the original balcony and kitchen in their own coordinates.
export function furnishYue(world) {
  const root=world.root;
  const matte=(color,props={})=>new THREE.MeshStandardMaterial({color,roughness:.58,...props});
  const bronze=matte(0x766451,{metalness:.45}), enamel=matte(0x497c78), china=matte(0xcde9e0);
  const oak=matte(0x85644a), oakLight=matte(0xa9825f), cream=matte(0xf2eadc);
  function mesh(parent,geometry,material,x,y,z){
    const object=new THREE.Mesh(geometry,material);object.position.set(x,y,z);parent.add(object);return object;
  }
  function oval(parent,material,x,y,z,w,h,d){
    const part=mesh(parent,new THREE.SphereGeometry(1,16,10),material,x,y,z);part.scale.set(w,h,d);return part;
  }
  const box=(p,m,x,y,z,w,h,d)=>mesh(p,new THREE.BoxGeometry(w,h,d),m,x,y,z);
  const ring=(p,m,x,y,z,r,t)=>mesh(p,new THREE.TorusGeometry(r,t,8,24),m,x,y,z);
  const pane=new THREE.MeshPhysicalMaterial({color:0xaed9d8,transparent:true,opacity:.065,depthWrite:false,roughness:.05,side:THREE.DoubleSide});
  box(root,pane,1.55,1.83,8.98,3.1,1.59,.022);
  box(root,pane,6.14,1.83,8.98,4.04,1.59,.022);
  for(const x of [.05,2.08,4.1,6.12,8.15])box(root,bronze,x,1.84,8.98,.032,1.62,.035);
  box(root,bronze,4.08,2.65,8.98,8.16,.045,.055);
  for(const x of [.03,8.15]){box(root,pane,x,1.35,8.31,.02,2.58,1.35);box(root,bronze,x,2.65,8.31,.035,.035,1.35);}

  const lagoon=createLagoon(world);
  buildSideLandscape(root,world.mats);
  const deli=buildDeli(world);
  const bakery=buildBakery(world,world.mats);
  const updateStairDoor=buildObservationHall(root,world.textures.wood);
  const christmasGifts=buildChristmasGifts(world);
  world.christmasGifts=christmasGifts;

  // The whale is an actual lamp with a body, flukes and two eyes.
  const lampGroup=new THREE.Group();lampGroup.position.set(F.whaleTable[0]-6.74,0,F.whaleTable[1]-8.46);root.add(lampGroup);
  const lightMat=matte(0xffdfa4,{emissive:0xffb451,emissiveIntensity:1});
  mesh(lampGroup,new THREE.CylinderGeometry(.29,.29,.045,20),oak,6.74,.60,8.46);
  mesh(lampGroup,new THREE.CylinderGeometry(.045,.09,.59,12),bronze,6.74,.30,8.46);
  oval(lampGroup,lightMat,6.73,.78,8.45,.22,.14,.12);
  for(const sign of [-1,1]){const f=oval(lampGroup,lightMat,6.51,.82,8.45+sign*.061,.103,.034,.049);f.rotation.z=-.28;f.rotation.y=sign*.6;}
  oval(lampGroup,matte(0x463e30),6.86,.82,8.35,.014,.014,.014);
  const light=new THREE.PointLight(0xffbf76,1.1,2.3);light.position.set(6.74,.92,8.45);lampGroup.add(light);

  // Kitchen kettle + cocoa canister on the stove counter
  const kettle=new THREE.Group();kettle.position.set(2.76,.986,.53);root.add(kettle);
  oval(kettle,enamel,0,.14,0,.16,.17,.15);mesh(kettle,new THREE.CylinderGeometry(.105,.13,.035,18),bronze,0,.275,0);
  oval(kettle,bronze,0,.305,0,.028,.025,.028);ring(kettle,bronze,-.125,.155,0,.119,.021);
  const spout=mesh(kettle,new THREE.ConeGeometry(.066,.19,12),enamel,.165,.17,0);spout.rotation.z=-.92;
  const cocoaTin=new THREE.Group();cocoaTin.position.set(2.32,.924,.52);root.add(cocoaTin);
  mesh(cocoaTin,new THREE.CylinderGeometry(.055,.055,.14,20),matte(0x5b3523),0,.07,0);
  mesh(cocoaTin,new THREE.CylinderGeometry(.0565,.0565,.046,20),cream,0,.072,0);
  mesh(cocoaTin,new THREE.CylinderGeometry(.058,.058,.02,20),bronze,0,.145,0);

  // Mug: supports both amber tea and velvety hot cocoa with floating marshmallows
  const teaColor=new THREE.Color(0xae702e), cocoaColor=new THREE.Color(0x4b2919);
  const cup=new THREE.Group();
  const cupBody=mesh(cup,new THREE.CylinderGeometry(.096,.067,.145,24,1,true),china,0,.075,0);
  cupBody.material.side=THREE.DoubleSide;
  mesh(cup,new THREE.CircleGeometry(.066,20),china,0,.004,0).rotation.x=Math.PI/2;
  ring(cup,china,.103,.089,0,.047,.013);
  const liquidMat=matte(0xae702e,{roughness:.32});
  const tea=mesh(cup,new THREE.CircleGeometry(.085,24),liquidMat,0,.13,0);tea.rotation.x=-Math.PI/2;
  const marshmallows=new THREE.Group();marshmallows.position.set(0,.136,0);cup.add(marshmallows);
  const mallowMat=matte(0xfff8ee,{roughness:.75});
  for(const [mx,mz,rot] of [[-.024,-.014,.2],[.025,-.008,-.3],[.003,.024,.15]]){
    const m=mesh(marshmallows,new THREE.CylinderGeometry(.016,.016,.018,12),mallowMat,mx,0,mz);
    m.rotation.z=rot*.4;
  }
  const steamMat=new THREE.MeshBasicMaterial({color:0xeef5f0,transparent:true,opacity:.22,depthWrite:false});
  const cupSteam=oval(cup,steamMat,0,.20,0,.032,.065,.032);cupSteam.visible=false;
  root.add(cup);cup.position.set(1.9,.923,.6);
  const steam=oval(kettle,steamMat,.19,.36,0,.033,.10,.032);

  // Snack prop builders (reused on cabinet shelves and in Yueyue's hand)
  const goldFoil=matte(0xdcb44a,{metalness:.35,roughness:.38});
  const fishGold=matte(0xd69438), kraft=matte(0xdcc299), chipCoral=matte(0xe66838), chipSun=matte(0xf2c144);
  const chocoDark=matte(0x3b2015), chocoWrap=matte(0x9b332a);
  const candyWhite=matte(0xfaf6ee), candyBlue=matte(0x2859a8), candyRed=matte(0xc83c3c);
  const noriGreen=matte(0x1f5c3a,{roughness:.55}), noriLeaf=matte(0x132b1c,{roughness:.45}), noriMint=matte(0x63a674);
  const pudCup=matte(0xf0f7ff,{roughness:.22,metalness:.05}), pudBody=matte(0xfae28c,{roughness:.3}), pudCaramel=matte(0x8a4212,{roughness:.2}), pudChill=matte(0xbfe4f8,{roughness:.25});
  const crepePlate=matte(0xfbf7f2,{roughness:.28}), crepeGold=matte(0xf2d184,{roughness:.58}), crepeCream=matte(0xfffaf0,{roughness:.68});
  const berryRed=matte(0xd93848,{roughness:.38}), berryPink=matte(0xf28b9b,{roughness:.52}), berryLeaf=matte(0x3f8c47,{roughness:.55});

  function buildSnackMesh(kind, scale=1){
    const g=new THREE.Group();
    if(kind==='fish'){
      box(g,kraft,0,.055,0,.09,.105,.036);
      box(g,matte(0xb99664),0,.112,0,.094,.014,.038);
      const body=oval(g,fishGold,-.006,.056,.021,.028,.013,.007);body.rotation.z=.18;
      const tail=oval(g,fishGold,.024,.062,.021,.011,.012,.005);tail.rotation.z=-.4;
    } else if(kind==='chips'){
      const bag=oval(g,chipCoral,0,.068,0,.054,.068,.03);
      bag.scale.set(.054,.068,.03);
      box(g,chipSun,0,.07,0,.082,.034,.052);
      box(g,chipCoral,0,.136,0,.096,.014,.016);
      box(g,chipCoral,0,.006,0,.092,.012,.016);
    } else if(kind==='chocolate'){
      box(g,chocoWrap,0,.042,0,.068,.076,.02);
      box(g,goldFoil,0,.082,0,.064,.024,.018);
      box(g,chocoDark,0,.104,0,.06,.028,.015);
      box(g,chocoDark,-.015,.108,.009,.022,.018,.006);
      box(g,chocoDark,.015,.108,.009,.022,.018,.006);
    } else if(kind==='rabbit'){
      const cyl=mesh(g,new THREE.CylinderGeometry(.021,.021,.078,16),candyWhite,0,.048,0);
      cyl.rotation.z=Math.PI/2;
      for(const dx of [-.022,.022]){
        const band=mesh(g,new THREE.CylinderGeometry(.022,.022,.009,16),candyBlue,dx,.048,0);
        band.rotation.z=Math.PI/2;
      }
      const mid=mesh(g,new THREE.CylinderGeometry(.0222,.0222,.012,16),candyRed,0,.048,0);
      mid.rotation.z=Math.PI/2;
      for(const sign of [-1,1]){
        const twist=mesh(g,new THREE.ConeGeometry(.018,.026,10),candyWhite,sign*.052,.048,0);
        twist.rotation.z=sign>0?-Math.PI/2:Math.PI/2;
      }
    } else if(kind==='seaweed'){
      box(g,noriGreen,0,.052,0,.096,.096,.024);
      box(g,noriMint,0,.054,.013,.078,.044,.004);
      box(g,goldFoil,0,.022,.013,.092,.012,.004);
      box(g,noriGreen,0,.104,0,.098,.010,.014);
      box(g,noriGreen,0,.004,0,.098,.008,.014);
      box(g,noriLeaf,-.016,.116,.002,.034,.024,.005).rotation.z=.12;
      box(g,noriLeaf,.016,.115,-.002,.034,.022,.005).rotation.z=-.1;
    } else if(kind==='pudding'){
      mesh(g,new THREE.CylinderGeometry(.044,.034,.068,18),pudCup,0,.038,0);
      mesh(g,new THREE.CylinderGeometry(.040,.032,.056,18),pudBody,0,.044,0);
      mesh(g,new THREE.CylinderGeometry(.038,.040,.015,18),pudCaramel,0,.074,0);
      const rim=mesh(g,new THREE.TorusGeometry(.044,.0045,8,20),pudChill,0,.074,0);
      rim.rotation.x=Math.PI/2;
    } else if(kind==='strawberry_crepe'){
      mesh(g,new THREE.CylinderGeometry(.052,.042,.008,18),crepePlate,0,.005,0);
      const layers=[
        [.013,.007,crepeGold],[.020,.008,crepeCream],[.027,.006,crepeGold],
        [.035,.010,berryPink],[.043,.006,crepeGold],[.051,.009,crepeCream],[.058,.006,crepeGold]
      ];
      for(const [ly,lh,lm] of layers){
        const wedge=mesh(g,new THREE.CylinderGeometry(.044,.045,lh,3),lm,0,ly,0);
        wedge.rotation.y=Math.PI/6;
      }
      oval(g,crepeCream,0,.066,-.004,.016,.009,.016);
      const berry=mesh(g,new THREE.ConeGeometry(.013,.024,12),berryRed,0,.080,-.004);
      berry.rotation.z=.1;
      oval(g,berryLeaf,0,.069,-.004,.012,.004,.012);
    }
    g.scale.setScalar(scale);
    return g;
  }

  // Kitchen snack cabinet along the north wall beside the counter
  const cabinet=new THREE.Group();cabinet.position.set(F.snack[0],0,F.snack[1]);root.add(cabinet);
  box(cabinet,oak,0,.78,-.16,.48,1.52,.024);
  for(const sx of [-.23,.23]) box(cabinet,oak,sx,.78,0,.024,1.52,.34);
  box(cabinet,oakLight,0,1.55,0,.50,.032,.36);
  box(cabinet,matte(0x5c4432),0,.04,0,.46,.08,.31);
  box(cabinet,cream,0,.78,-.144,.43,1.44,.008);
  const shelfY={fish:1.35,chips:1.155,chocolate:.96,rabbit:.765,seaweed:.57,pudding:.375,strawberry_crepe:.18};
  const shelfCap={fish:6,chips:6,chocolate:6,rabbit:6,seaweed:6,pudding:6,strawberry_crepe:3};
  const shelfItems={fish:[],chips:[],chocolate:[],rabbit:[],seaweed:[],pudding:[],strawberry_crepe:[]};
  for(const [kind,y] of Object.entries(shelfY)){
    box(cabinet,oakLight,0,y,0,.44,.020,.32);
    box(cabinet,bronze,0,y+.014,.155,.43,.007,.007);
    const cap=shelfCap[kind]||6;
    for(let i=0;i<cap;i++){
      const col=i%3, row=Math.floor(i/3);
      const item=buildSnackMesh(kind,.80);
      item.position.set((col-1)*.128,y+.011,cap<=3?.02:(.055-row*.105));
      item.rotation.y=(col-1)*-.08;
      cabinet.add(item);
      shelfItems[kind].push(item);
    }
  }
  if(Array.isArray(world.hotspots)){
    const hs=new THREE.Mesh(new THREE.CylinderGeometry(.38,.38,1.5,10),new THREE.MeshBasicMaterial({transparent:true,opacity:0,depthWrite:false}));
    hs.position.set(F.snack[0],.75,F.snack[1]+.06);
    hs.userData.hotspot={title:'零食柜',sub:'分格摆着小鱼干、薯片、巧克力、大白兔奶糖、海苔（脆脆的）、布丁（凉的）和草莓千层',room:'kitchen',spot:'snack',label:'零食柜前'};
    hs.name='hotspot:零食柜';
    root.add(hs);
    world.hotspots.push(hs);
  }

  // Hand-held snack prop (left hand, independent of right-hand drink mug)
  const heldSnack=new THREE.Group();heldSnack.visible=false;root.add(heldSnack);
  const heldVariants={
    fish:buildSnackMesh('fish',1.12),
    chips:buildSnackMesh('chips',1.12),
    chocolate:buildSnackMesh('chocolate',1.18),
    rabbit:buildSnackMesh('rabbit',1.25),
    seaweed:buildSnackMesh('seaweed',1.14),
    pudding:buildSnackMesh('pudding',1.18),
    strawberry_crepe:buildSnackMesh('strawberry_crepe',1.18),
    ...Object.fromEntries([...boardDefaults,...mealDefaults].map(({id})=>[id,serving(id,1.16)]))
  };
  for(const v of Object.values(heldVariants)){v.visible=false;heldSnack.add(v);}

  let life={whaleLamp:true},her=null,env={hour:14,lamp:true,asleep:false},lastFrameT=0;
  function orientYaw(view,cameraPosition){
    if(!her)return 0;
    if(view!=='eyes' && !her.gaze && !her.walking && her.spot==='free' && cameraPosition){
      return Math.atan2(cameraPosition.x-her.pos[0],cameraPosition.z-her.pos[1]);
    }
    return Math.PI-(Number(her.facing)||0)*Math.PI/180;
  }
  function updateProps(t=0,view='overview',cameraPosition=null){
    const isCocoa=life.drink==='cocoa';
    liquidMat.color.copy(isCocoa?cocoaColor:teaColor);
    marshmallows.visible=Boolean(life.cup && isCocoa);
    tea.visible=Boolean(life.cup);
    cupSteam.visible=Boolean(life.cup && life.temperature==='热');
    if(cupSteam.visible) cupSteam.scale.y=.055+Math.sin(t*.0045)*.016;

    const pantry=life.pantry||{};
    for(const [kind,items] of Object.entries(shelfItems)){
      const count=Number.isFinite(Number(pantry[kind]))?Number(pantry[kind]):items.length;
      for(let i=0;i<items.length;i++) items[i].visible=i<count;
    }

    const yaw=orientYaw(view,cameraPosition);
    const fx=Math.sin(yaw), fz=Math.cos(yaw), rx=Math.cos(yaw), rz=-Math.sin(yaw);

    const _petCup = life.cupOwner ? life.cupOwner==='pet' : (Boolean(life.cup) && life.cup !== (life.ownerName || '主人') && life.cup !== '主人');
    if(_petCup && her){
      if(her.asleep || her.pose==='lie'){
        cup.position.set(10.24,.516,.42);
        cup.rotation.set(0,0,0);
      } else if(view==='eyes'){
        const eye=eyeY(her);
        const side=life.snack?.15:.08, fwd=.38;
        const sipLift=life.drinking?.06+Math.sin(t*.006)*.014:0;
        cup.position.set(her.pos[0]+fx*fwd+rx*side, eye-.25+sipLift, her.pos[1]+fz*fwd+rz*side);
        cup.rotation.set(life.drinking?-.18:0, yaw, 0);
      } else {
        const baseY=(her.pose==='sit'?.50:.74)+(her.elev||0);
        const side=life.snack?.19:(life.drinking?.02:.07);
        const fwd=life.drinking?.25:.23;
        const sipLift=life.drinking?.09+Math.sin(t*.006)*.016:0;
        cup.position.set(her.pos[0]+fx*fwd+rx*side, baseY+sipLift, her.pos[1]+fz*fwd+rz*side);
        cup.rotation.set(life.drinking?-.22:0, yaw, 0);
      }
    } else if(life.cupOwner ? life.cupOwner==='owner' : Boolean(life.cup && (life.cup === (life.ownerName || '主人') || life.cup === '主人'))){
      cup.position.set(F.whaleTable[0]+.09,.622,F.whaleTable[1]-.15);cup.rotation.set(0,Math.PI,0);
    } else {
      cup.position.set(1.9,.923,.6);cup.rotation.set(0,0,0);
    }

    const sk=life.snack||'';
    if(sk && heldVariants[sk] && her && !her.asleep && her.pose!=='lie'){
      heldSnack.visible=true;
      for(const [k,v] of Object.entries(heldVariants)) v.visible=(k===sk);
      const served=isMeal(sk)&&her.room==='deli'&&her.spot==='window'&&her.pose==='sit'&&!her.walking;
      heldSnack.scale.setScalar(served?1.78:1);
      if(served){
        // A plate rests on the mat even when she pauses for a drink or a chat.
        heldSnack.position.set(F.deliChair[0]-.028,.879,F.deliTable[1]-.03);
        heldSnack.rotation.set(0,0,0);
        return;
      }
      const eatLift=life.eating?.09+Math.sin(t*.008)*.018:0;
      if(view==='eyes'){
        const eye=eyeY(her);
        const side=-.15, fwd=.38;
        heldSnack.position.set(her.pos[0]+fx*fwd+rx*side, eye-.26+eatLift, her.pos[1]+fz*fwd+rz*side);
      } else {
        const baseY=(her.pose==='sit'?.45:.58)+(her.elev||0);
        const side=_petCup?-.19:-.14, fwd=.24;
        heldSnack.position.set(her.pos[0]+fx*fwd+rx*side, baseY+eatLift, her.pos[1]+fz*fwd+rz*side);
      }
      heldSnack.rotation.set(life.eating?.16:0, yaw, life.eating?Math.sin(t*.008)*.08:0);
    } else {
      heldSnack.visible=false;
    }
  }

  return {
    ready:lagoon.ready,
    set(state){
      lagoon.hour(state?.hour);
      life=state?.life||life;
      her=state?.her;
      env={hour:state?.hour??14,lamp:state?.env?.lamp!==false,asleep:Boolean(state?.her?.asleep)};
      deli.update(life,state?.hour,state?.her);
      bakery.updateMenu(life?.shop);
      bakery.updateLight(state?.hour);
      christmasGifts.update(lastFrameT||(typeof performance!=='undefined'?performance.now():0),life,env);
      light.intensity=life.whaleLamp?1.25:0;
      lightMat.emissiveIntensity=life.whaleLamp?1.05:.02;
      steam.visible=life.kettle==='boiling';
      updateProps(0,'overview',null);
    },
    frame(t,view,cameraPosition,display){
      if (display) her=display;
      lastFrameT=t;
      updateStairDoor(t,her,view==='overview'?null:cameraPosition);
      lagoon.frame(t,cameraPosition);
      deli.frame(t);
      christmasGifts.update(t,life,env);
      steam.scale.y=.08+Math.sin(t*.004)*.022;
      updateProps(t,view,cameraPosition);
    }
  };
}
