// One coordinate system for the house worker, spectators and the private camera.
// Metres, +X east, -Z north; positive yaw clockwise, pitch up. Time is house ms.
export const rad = Math.PI / 180;
export const wrap = a => ((a % 360) + 360) % 360;
export const delta = a => wrap(a + 180) - 180;
const clamp = (x,a,b) => Math.min(b,Math.max(a,x));
export const eyeY = h => (h.elev || 0) + (h.walking ? 1.32 :
  h.asleep || h.pose === 'lie' ? .33 : h.pose === 'sit' ? .82 : 1.32);
const restPitch=(h,l)=>h.walking ? -5 : h.room==='deli' && h.spot==='window' && l?.snack ? -19 :
  h.room==='observatory' ? 3 : h.room==='balcony' && h.spot==='chair' ? -15 : -5;
export function eyeFrame(h,l,now,aspect=16/9){
  const forward=wrap(h.facing || 0), g=h.gaze;
  let yaw=forward,pitch=restPitch(h,l);
  if(g){
    const x=clamp((now-g.at)/g.ms,0,1), s=x*x*(3-2*x);
    yaw=wrap(g.from+g.arc*s);
    pitch=g.tilt+(g.pitch-g.tilt)*s;
  }
  // Small movements belong to the neck. At a full turn the torso faces the
  // same way, avoiding a left/right discontinuity across the ±180° seam.
  const rel=delta(yaw-forward);
  const neck=clamp(rel,-54,54)*clamp((180-Math.abs(rel))/60,0,1);
  const body=wrap(yaw-neck);
  const y=yaw*rad,p=pitch*rad;
  const dir=[Math.sin(y)*Math.cos(p),Math.sin(p),-Math.cos(y)*Math.cos(p)];
  const pos=[h.pos[0],eyeY(h),h.pos[1]];
  // Fixed vertical field, widening vertically for narrow screens.
  const fov=clamp(2*Math.atan(.79/aspect)/rad,57,100);
  return {yaw,pitch,body,neck,dir,pos,fov,look:pos.map((v,i)=>v+dir[i]*4)};
}
export function turnEyes(h,l,now,target){
  if(h.asleep)throw Error('还在睡，醒来才能转头看。');
  const f=eyeFrame(h,l,now);
  let yaw=f.yaw,pitch=f.pitch;
  const [op,a,b,...extra]=String(target||'').trim().toLowerCase().split(/[\s,，]+/);
  const bad=()=>{throw Error('转头用 left/right 1~180、up/down 1~85、back、front 或 to 方位角 仰角。');};
  if(extra.length)bad();
  if(op==='to'){
    if(!Number.isFinite(+a)||Math.abs(+a)>360 || (b!=null && (!Number.isFinite(+b)||Math.abs(+b)>85)))bad();
    yaw=+a; pitch=b==null?pitch:+b;
  }else if(['left','right','up','down'].includes(op)){
    const side=op==='left'||op==='right';
    const angle=a==null?(side?45:20):+a;
    if(b!=null||!(angle>=1 && angle<=(side?180:85)))bad();
    if(side)yaw+=angle*(op==='left'?-1:1);
    else pitch=clamp(pitch+angle*(op==='down'?-1:1),-85,85);
  }else if(op==='back' && a==null) yaw+=180;
  else if(op==='front' && a==null){ yaw=h.facing;pitch=restPitch(h,l); }
  else bad();
  const arc=op==='right' && +a===180 ? 180 : delta(yaw-f.yaw);
  return {from:f.yaw,tilt:f.pitch,at:now,arc,pitch,ms:Math.round(165+Math.hypot(arc,pitch-f.pitch)*3.5)};
}
export function poseKey(h){
  return h.route?'r'+h.route.departAt:[h.room,h.spot,h.pose,h.asleep,(h.freePos||[]).join(',')].join('/');
}
export function bindGaze(s,h,now){
  if(s.sight && s.sight.key!==poseKey(s.home))s.sight=null;
  h.gaze=s.sight?.g||null;
  const f=eyeFrame(h,s,now);
  h.eyes={yaw:Math.round(f.yaw*10)/10,pitch:Math.round(f.pitch*10)/10,body:Math.round(f.body*10)/10,
    height:f.pos[1],turning:!!h.gaze && now<h.gaze.at+h.gaze.ms};
}
