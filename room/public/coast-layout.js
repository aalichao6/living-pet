// The mesh, walking surface, and visual occluders share these metres.
import {yard} from './home-layout.js';
const rowsZ = [-11, -9, -7, -5, -3, -1, 1, 3, 5, 7, 8.3, 9.1, 9.8];
const reachWest = [4.7, 5.8, 6.4, 6.8, 7.3, 7.7, 7.3, 6.9, 6.1, 5.1, 3.7, 2.3, .9];
// 东侧向房屋/菜园外扩建一片平整海滨地基，用来建海风甜品店并留出步道与绿化缓冲带
const reachEast = [8.2, 11.4, 12.8, 13.0, 12.9, 13.6, 14.35, 14.65, 14.5, 13.38, 10.4, 6.4, .9];
// Per row: depth, west edge, east edge. Shared by the ground and the water.
export const banks = rowsZ.map((z, i) => [
  z, .08 - reachWest[i] - .34 * Math.sin(z * .9 - 1), 13.12 + reachEast[i] + .34 * Math.sin(z * .9 + 1)
]);


const smooth=(x,a,b)=>{const u=Math.max(0,Math.min(1,(x-a)/(b-a)));return u*u*(3-2*u);};
export function bankSample(x,z,f,sign,skirt=false){
  const seam = smooth(f, 0, .28);
  const lip = smooth(f, .70, 1);
  const coast = smooth(z, 6.3, 9.8);
  // Keep soil below the west flagstones and east deck/bakery pad, including edge triangles.
  let rise = sign < 0 ? smooth(-x, 1.36, 2.46) : 1;
  if (sign > 0) {
    const padX = smooth(x, 13.1, 14.0) * (1 - smooth(x, 24.5, 26.9));
    // The terrace reaches z=-6.82. Its enclosing terrain row must be level too.
    const padZ = smooth(z, -8.8, -7.0) * (1 - smooth(z, 7.0, 8.7));
    // The old wooden lookout stays on its original rise, away from the fork.
    const deckRise=(1-smooth(17.83,19.23,x))*smooth(1.67,2.95,z);
    rise *= 1 - padX * padZ * (1-deckRise);
  }
  const y = -.025 + rise * seam * (.18 + .12 * Math.sin(z * .75 + x * 1.2))
    - lip * .23 - coast * .24 - (skirt ? 1.25 : 0);
  return {y,lip,coast};
}
const strips=[-1,1].map(sign=>banks.map(([z,L,R])=>{
  const edge=sign<0?.08:13.12;
  return Array.from({length:13},(_,i)=>{
    const x=edge+((sign<0?L:R)-edge)*i/12;
    return [x,bankSample(x,z,i/12,sign).y];
  });
}));
function rowAt(z){
  let j=1;
  while(j<banks.length-1 && z>banks[j][0])j++;
  return [j-1,Math.min(1,Math.max(0,(z-banks[j-1][0])/(banks[j][0]-banks[j-1][0])))];
}
export function coastLimits(z){
  const [i,t]=rowAt(z);
  return [1,2].map(k=>banks[i][k]*(1-t)+banks[i+1][k]*t);
}
// Interpolate on the actual ACB or BCD face. The diagonal is B-C.
export function groundAt(x,z,sign=x<.08?-1:1){
  const [j,t]=rowAt(z),grid=strips[sign<0?0:1],u=grid[j],v=grid[j+1];
  const at=i=>u[i][0]*(1-t)+v[i][0]*t;
  let i=0;
  while(i<11 && sign*(x-at(i+1))>0)i++;
  const a=u[i],b=u[i+1],c=v[i],d=v[i+1];
  const left=at(i),diagonal=b[0]*(1-t)+c[0]*t;
  const end=at(i+1),xx=Math.max(Math.min(left,end),Math.min(Math.max(left,end),x));
  if(sign*(xx-diagonal)<=0)
    return a[1]*(1-t)+c[1]*t+(xx-left)/(b[0]-a[0])*(b[1]-a[1]);
  return b[1]*(1-t)+c[1]*t+(xx-diagonal)/(d[0]-c[0])*(d[1]-c[1]);
}
  const westBed=yard.x-yard.width/2-.18;
export const deckX = 16.42, deckZ = 3.67;
export function nearDeck(x,z,r) {
    return Math.abs(x-deckX) < 1.6+r && Math.abs(z-deckZ) < 1.47+r;
  }
export function nearBakeryOrPath(x,z,r) {
    // 避开海风甜品店底座 (18.0..22.2, -6.2..-0.6) 及东门至甜品店步道走廊
    if (x>15-r && x<24.5+r && z>-2.75-r && z<6.64+r) return true;
    if (Math.hypot(x-15.46,z+5.42)<1.40+r) return true;
    if (x > 17.5 - r && x < 22.7 + r && z > -6.6 - r && z < -0.2 + r) return true;
    if (x > 12.8 - r && x < 18.2 + r && z > -4.6 - r && z < -1.1 + r) return true;
    return false;
  }

export const trees=[[-5.0,-6.3,2.06],[-5.8,-2.8,2.30],[-4.9,1.6,1.90],
                                [16.5,-6.9,2.02],[23.6,-5.8,2.24],[24.77,-.63,2.02],[24.84,5.38,2.26],[18.52,6.91,1.96]];
export const bushes=[];
function shrub(x,z,size,i,sign,bloom){
    if(sign<0 && (x+size>westBed || (x>-2.45 && (Math.abs(z-yard.gate)<1.03+size || Math.abs(z-yard.entry)<1.05+size))))return;
    if(sign>0 && (nearDeck(x,z,size) || nearBakeryOrPath(x,z,size+.35)))return;
    bushes.push([x,z,size,i,sign,bloom]);
}
  for(const sign of [-1,1]){
    const edge=sign<0?.08:13.12;
    for(let i=0;i<21;i++){
      const z=-8.6+i*.77;
      const wave=.5+.5*Math.sin(i*2.13+sign);
      const distance=Math.min(4.8,4.9-.12*Math.max(z,0)**2);
      const x=edge+sign*Math.max(sign<0?2.92:1,distance-wave*1.8);
      const size=.24+wave*.34;
      shrub(x,z,size,i,sign,sign<0||i%3===0);
      shrub(x+sign*size*.72,z+.24,size*.68,i*2,sign,false);
    }
  }
  // Three low drifts along the outside of the lane, alternating gaps and blooms.
  for(const [z,x] of [[-1.94,-1.94],[.67,-2.03],[3.52,-1.96]]){
    shrub(x,z,.44,1,-1,true);
    shrub(x-.22,z+.46,.32,3,-1,false);
    shrub(x+.23,z-.34,.246,4,-1,true);
  }


export function coastY(x,z){
  if(x>=0 && x<=13.2)return z< -7.55 ? -.024 : 0;
  if(x<0 && x>=-1.16 && z>=-3.98 && z<=6.63)return .034;
  if(x>13.2 && Math.hypot(x-15.46,z+5.42)<1.37)return .015;
  if((x>=18.04&&x<=22.16&&z>=-6.17&&z<=-.63)||
      (x>=19.44&&x<=23.96&&z>=.62&&z<=6.34))return 0;
  const pad=Math.max(Math.abs(x-deckX)-1.33,Math.abs(z-deckZ)-1.14);
  const base=groundAt(x,z);
  return base+(.315-base)*(1-smooth(pad,0,.32));
}
