import {seasideTrees} from './coastal-light.js';
import {yard} from './home-layout.js';
import * as THREE from './vendor/three.module.js';

import {banks,bankSample,groundAt,nearDeck,nearBakeryOrPath,deckX,deckZ,trees,bushes} from './coast-layout.js';
export const bankOutline=banks.map(row=>new THREE.Vector3(...row));

export function buildSideLandscape(root, materials) {
  const landscape = new THREE.Group();
  landscape.name = 'Coastal side gardens';
  root.add(landscape);

  const grass = new THREE.Color(0x758f60);
  const sage = new THREE.Color(0x98a078);
  const sand = new THREE.Color(0xcdb48d);
  const soil = new THREE.Color(0x8d7254);
  const terrain = new THREE.MeshStandardMaterial({
    vertexColors: true, side: THREE.DoubleSide, roughness: 1,
    emissive: 0x3f4735, emissiveIntensity: .12,
  });

  function bank(edge, sign) {
    const rows = 12;
    const points = [], colors = [], faces = [];
    bankOutline.forEach((row, j) => {
      const z = row.x;
      const extension = sign < 0 ? edge - row.y : row.z - edge;
      for (let i = 0; i <= rows + 1; i++) {
        const skirt = i > rows;
        const f = Math.min(i / rows, 1);
        const x = edge + sign * f * extension;
        const {y,lip,coast}=bankSample(x,z,f,sign,skirt);
        points.push(x, y, z);
        const grassTone = .47 + .29 * Math.sin(z * 1.4 + x * 1.7);
        const tint = grass.clone().lerp(sage, grassTone)
          .lerp(sand, Math.max(lip, coast)).lerp(soil, skirt ? .77 : 0);
        colors.push(tint.r, tint.g, tint.b);
        if (i && j) {
          const d = j * (rows + 2) + i;
          const a = d - rows - 3, b = a + 1, c = d - 1;
          if (sign > 0) faces.push(a, c, b, b, c, d);
          else faces.push(a, b, c, b, d, c);
        }
      }
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
    geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    geo.setIndex(faces);
    geo.computeVertexNormals();
    const mesh = new THREE.Mesh(geo, terrain);
    mesh.receiveShadow = true;
    landscape.add(mesh);
  }
  bank(.08, -1);
  bank(13.12, 1);

  // Continue the two side gardens along the outside of the garden fence.
  const frontage = new THREE.PlaneGeometry(13.04, 3.55, 20, 6);
  frontage.rotateX(-Math.PI / 2);
  frontage.translate(6.6, -.024, -9.275);
  const frontPositions = frontage.getAttribute('position');
  const frontColors = [];
  for (let i = 0; i < frontPositions.count; i++) {
    const x = frontPositions.getX(i), z = frontPositions.getZ(i);
    const tone = .47 + .20 * Math.sin(x * 1.1 + z * 1.4);
    const edge = THREE.MathUtils.smoothstep(-z, 9.95, 11.05);
    const tint = grass.clone().lerp(sage, tone).lerp(sand, edge * .63);
    frontColors.push(tint.r, tint.g, tint.b);
  }
  frontage.setAttribute('color', new THREE.Float32BufferAttribute(frontColors, 3));
  const apron = new THREE.Mesh(frontage, terrain);
  apron.receiveShadow = true;
  landscape.add(apron);

  const pebble = new THREE.IcosahedronGeometry(1, 1);
  const foliage = new THREE.IcosahedronGeometry(1, 1);
  const board = new THREE.BoxGeometry(1, 1, 1);
  const flower = new THREE.IcosahedronGeometry(1, 0);
  const sandPath = new THREE.MeshStandardMaterial({ color: 0xcbb798, roughness: .97 });
  const leaves = new THREE.MeshStandardMaterial({ color: 0x507c53, roughness: .92, flatShading: true });
  const smallLeaves = new THREE.MeshStandardMaterial({ color: 0x7c935a, roughness: .92 });
  const flowers = [
    new THREE.MeshStandardMaterial({ color: 0xd6b783, roughness: .7 }),
    new THREE.MeshStandardMaterial({ color: 0xada0c5, roughness: .8 }),
  ];
  const decorations = [];
  function place(geometry, material, x, y, z, w, h, d, yaw = 0) {
    const object = new THREE.Mesh(geometry, material);
    object.position.set(x, y, z);
    object.scale.set(w, h, d);
    object.rotation.y = yaw;
    decorations.push(object);
    return object;
  }

  // The west path is paved by the garden. Keep its edges and both corners clear.
  // 东侧鹅卵石仅保留主屋卧室窗外至木栈台南段，避免与菜园东门新建甜品店石板步道冲突或断头
  for(let i=3;i<7;i++){
    const z=0.45+i*.88;
    const x=13.12+1.27+.72*Math.sin(z*.32+.8);
    if(!nearDeck(x,z,.70) && !nearBakeryOrPath(x,z,.55))place(pebble,sandPath,x,.205,z,.64,.108,.45,.23*Math.sin(i));
    if(!nearDeck(x+.46,z+.36,.34) && !nearBakeryOrPath(x+.46,z+.36,.40))place(pebble,sandPath,x+.46,.17,z+.36,.32,.11,.30,i);
  }
  const beds=[];
  function shrub(x,z,size,i,sign,bloom){
    const y=groundAt(x,z,sign)+size*.46;
    beds.push([x,y,z,size]);
    place(foliage,i%3?leaves:smallLeaves,x,y,z,size,size*.71,size*.81,i).castShadow=true;
    if(bloom)for(let j=0;j<4;j++){
      const a=i+j*2.4, r=size*.48;
      place(flower,flowers[(i+j)%2],x+Math.cos(a)*r,y+size*.59,z+Math.sin(a)*r,.073,.042,.072,a);
    }
  }
  for(const spec of bushes)shrub(...spec);
  seasideTrees(landscape,trees,groundAt,beds);

  for (let i = 0; i < 12; i++) {
    place(board, i % 4 === 0 ? materials.oakLight : materials.oak, deckX, .25,
      deckZ - 1.045 + i * .19, 2.66, .13, .182);
  }
  for (const x of [15.64, 17.20]) {
    for (const z of [3.55, 4.02]) place(board, materials.walnut, x, .475, z, .08, .37, .08);
    place(board, materials.walnut, x, .84, 3.56, .085, .37, .08);
  }
  place(board, materials.oakLight, deckX, .67, 3.78, 1.78, .095, .53);
  for (const y of [.86, 1.02]) place(board, materials.oak, deckX, y, 3.55, 1.80, .13, .064);
  for (const [x,z] of [[15.1,4.83],[17.7,2.49]]) {
    place(board, materials.walnut, x, .53, z, .10, .54, .10);
    place(board, materials.brass, x, .84, z, .21, .09, .21);
    place(board, materials.linen, x, .98, z, .17, .21, .17);
    place(board, materials.brass, x, 1.11, z, .24, .06, .24);
  }
  const batches = new Map();
  for (const object of decorations) {
    const key = `${object.geometry.id}:${object.material.id}:${object.castShadow}`;
    if (!batches.has(key)) batches.set(key, []);
    batches.get(key).push(object);
  }
  for (const objects of batches.values()) {
    const { geometry, material, castShadow } = objects[0];
    const mesh = new THREE.InstancedMesh(geometry, material, objects.length);
    mesh.castShadow = castShadow;
    mesh.receiveShadow = true;
    objects.forEach((object, index) => {
      object.updateMatrix();
      mesh.setMatrixAt(index, object.matrix);
    });
    landscape.add(mesh);
  }
}
