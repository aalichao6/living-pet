import {coastY} from './coast-layout.js';
// Shared coordinates for navigation, room snapshots and the two camera modes.
export const deckY=-4.05;
export const mainFloorY=0;
export const stair={left:3.08,right:4.16,entry:9,landing:12.82,end:13.65,headroom:2.475};
export function stairFloorY(z){
  const progress=Math.max(0,Math.min(1,(z-stair.entry)/(stair.landing-stair.entry)));
  return mainFloorY+(deckY-mainFloorY)*progress;
}
export const lowerRooms=[
  {id:'observatory',name:'-1 楼 · 海底观景厅',bounds:[4.14,9.15,12.55,14.55]},
  {id:'sea_stairs',name:'海景楼梯',bounds:[3.1,9.0,4.14,13.65]}
];
export const lowerSpots={
  observatory:{
    window:{pos:[8.25,13.50],pose:'stand',facing:180,label:'负一楼全景窗前',access:'deep_window'},
    bench:{pos:[10.92,11.4],pose:'sit',facing:180,elev:.495,label:'海底观景厅长椅',access:'deep_bench'}
  },
  sea_stairs:{landing:{pos:[3.62,13.03],pose:'stand',facing:90,label:'海景楼梯下层平台',access:'deep_landing'}}
};
export function floorLevel(x,z){
  if(z<stair.entry)return coastY(x,z);
  if(x>=3.1&&x<4.14&&z<=stair.end)return stairFloorY(z);
  if(x>=4.14&&x<=12.55&&z>=9.15&&z<=14.55)return deckY;
  return mainFloorY;
}
