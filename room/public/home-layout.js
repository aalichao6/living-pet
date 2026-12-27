// Coordinates are metres in the room's X/Z plane. No DOM dependencies.
export const yard = Object.freeze({x:-.65, width:1, entry:6.25, gate:-3.6, lane:.72});
export const bakery = Object.freeze({
  x0: 18.2, x1: 22.0, z0: -6.0, z1: -0.8, h: 2.74,
  doorZ: -2.02, doorWidth: 1.15, doorHeight: 2.15,
  eastGateZ: -3.60
});
// The fence footing ends at 13.28. Tangents are parallel to the thresholds.
export function shopWalk(t) {
  const u=Math.max(0,Math.min(1,t));
  return [13.28+4.07*t, bakery.eastGateZ+(bakery.doorZ-bakery.eastGateZ)*u*u*(3-2*u)];
}
// A single centreline for the paving, pick surface and pathfinder. +Z is right from the garden.
export const deli=Object.freeze({x0:19.6,x1:23.8,z0:.78,z1:6.18,doorZ:1.94,doorWidth:1.26,h:2.77});
export function deliWalk(t) {
  const [x,z]=shopWalk(.625), u=1-t;
  return [x*u**3+3*16.68*u*u*t+3*17.1*u*t*t+19.13*t**3,
          z*u**3+3*(-1.29)*u*u*t+3*deli.doorZ*u*t*t+deli.doorZ*t**3];
}
export const plots = Object.freeze(Array.from({length:8},(_,id)=>Object.freeze({
  id, x:[2,4.7,7.4,10.1][id%4], z:id<4?-2.2:-5, width:2.05, depth:1.65
})));

// Horizontal furniture footprint [centre x, centre z, width, depth].
// Positions used by meshes, navigation and interaction targets must agree.
export const furniture = Object.freeze({
  dining:[2.1,4.9,1.50,.90], northSeat:[2.1,4.2,.46,.46], diningSeat:[2.1,5.60,.46,.46],
  coffee:[6.30,3.68,1.16,.60], sofa:[6.30,5.20,2.16,.97],
  water:[4.46,7.22,.44,.44], floorLamp:[8.04,3.81,.4,.4],
  leaf:[7.99,7.20,.49,.49], diningLeaf:[3.46,7.21,.38,.38],
  tv:[6.30,.38,2.22,.50], shelf:[8.15,1.75,.30,1.46],
  snack:[4.19,.37,.50,.36], kitchenLeaf:[4.79,.51,.42,.42],
  fridge:[.70,2.70,.83,.70], counter:[2.1,.60,3.62,.70], sideCounter:[.59,1.57,.68,1.44],
  bed:[11.5,1.26,2.34,2.27], bedside:[10.1,.56,.48,.51],
  desk:[8.855,2.34,.70,1.42], officeSeat:[9.46,2.34,.46,.46],
  wardrobe:[12.15,4.04,1.60,.53], credenza:[11.33,5.41,.80,.18],
  vanity:[12.79,6.62,.66,1.02], toilet:[11.255,6.15,.65,.61],
  showerGlass:[12.0,7.6,.04,.99], bathLeaf:[12.84,7.78,.25,.25],
  washer:[10.38,6.23,.65,.62], rack:[9.11,7.15,.99,.56],
  lounge:[7.52,8.30,.54,1.19], whaleTable:[6.78,8.645,.58,.58], teaTable:[2.26,8.66,.38,.38],
  mint:[1.43,8.70,.42,.42], porchLeaf:[.59,8.55,.52,.52],
  railLeaf:[5.10,8.70,.36,.36], chairLeaf:[7.96,7.88,.31,.31],
  bench:[10.92,11.36,1.85,.68],
  shoe:[.27,5.30,.38,.82],
  deliCounter:[22.68,2.89,.84,3.0], deliHearth:[23.51,2.89,.41,3.25],
  deliShowcase:[19.98,4.21,.59,2.50], deliTable:[21.7,5.61,2.55,.64],
  deliChair:[21.7,4.84,.45,.44], deliSpare:[22.65,4.84,.45,.44],
  bakeryCupboard:[20.1,-5.72,2.94,.36],bakeryDoorLeaf:[18.80,-1.418,.99,.085],
  bakeryCounter:[21.18,-4.05,.76,2.90],
  bakeryShowcase:[18.68,-4.30,.46,2.20],
  bakeryTable:[20.98,-1.55,.64,.64],
});
const stand = (pos,facing)=>({pos,facing,pose:'stand'});
const seat = (key,elev,facing)=>({pos:furniture[key].slice(0,2),pose:'sit',elev,facing});
export const anchors=Object.freeze({
  'balcony/chair':seat('lounge',.438,180),
  'balcony/plant':stand([1.43,8.10],180), 'balcony/rail':stand([2.87,8.39],180),
  'her_room/bed':{pos:[11.4,1.32],pose:'lie',elev:.52,facing:180},
  'her_room/desk':seat('officeSeat',.52,-90),
  'her_room/bedside':stand([9.98,1.32],0),
  'her_room/window':stand([12.55,2.94],90),
  'her_room/wardrobe':stand([12.15,3.34],180),
  'corridor/gallery':stand([10.32,4.93],0),
  'bathroom/toilet':{pos:[11.32,6.15],pose:'sit',elev:.5,facing:90},
  'bathroom/sink':stand([12.03,6.61],90),
  'bathroom/shower':stand([11.51,7.60],-90),
  'laundry/washer':stand([9.62,6.23],90),
  'kitchen/dining':seat('diningSeat',.516,0),
  'kitchen/snack':stand([4.06,1.24],0),
  'living/water':stand([furniture.water[0],6.69],180),
  'living/sofa':{...seat('sofa',.48,0),pos:[6.30,5.145]},
  'living/tv':{pos:[6.3,2.86],pose:'sit',elev:.02,facing:0}, 'living/shelf':stand([7.59,1.75],90),
  'deli_path/front':stand(deliWalk(1),90),
  'deli/counter':stand([21.64,2.86],90),
  'deli/showcase':stand([20.97,3.83],-90),
  'deli/window':seat('deliChair',.48,180),
  'bakery/counter':stand([20.12,-3.28],90),
  'bakery/showcase':stand([19.55,-4.55],-90),
  'bakery/window':stand([19.85,-1.55],180),
  'bakery_path/front':stand([17.35,-2.02],90),
  'bakery_path/walk':stand(shopWalk(.5),90),
});
// Pick a visible object, then walk to its use position.
export const pickTargets=Object.freeze({
  '阳台观景窗':[2.87,8.93,.87,.4], '躺椅':[7.52,8.30,.46,.41], '花盆':[1.43,8.7,.48,.35],
  '书桌':[8.91,2.34,.84,.55], '衣柜':[12.15,4.03,1.04,.66],
  '洗手台':[12.80,6.62,.74,.37], '马桶':[11.3,6.15,.43,.32], '淋浴':[11.5,7.64,1.04,.48],
  '洗衣机':[10.38,6.23,.54,.41], '画廊墙':[10.35,4.56,1.49,.54],
  '餐桌':[2.1,4.9,.78,.68], '饮水机':[...furniture.water.slice(0,2),.74,.29],
  '电视':[6.3,.32,1.13,.81], '茶几':[...furniture.coffee.slice(0,2),.40,.49],
  '沙发':[6.3,5.2,.52,.87], '书架':[8.1,1.75,1.03,.51],
  '冰箱':[.73,2.7,.97,.44], '水槽':[1.22,.59,.89,.37], '灶台':[2.9,.59,.98,.37],
  '鞋柜':[.26,5.30,.67,.36]
});
