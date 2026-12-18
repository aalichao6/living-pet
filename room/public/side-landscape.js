import {yard} from './home-layout.js';
import * as THREE from './vendor/three.module.js';

const rowsZ = [-11, -9, -7, -5, -3, -1, 1, 3, 5, 7, 8.3, 9.1, 9.8];
const reach = [4.7, 5.8, 6.4, 6.8, 7.3, 7.7, 7.3, 6.9, 6.1, 5.1, 3.7, 2.3, .9];
// Per row: depth, west edge, east edge. Shared by the ground and the water.
export const bankOutline = rowsZ.map((z, i) => new THREE.Vector3(
  z, .08 - reach[i] - .34 * Math.sin(z * .9 - 1), 13.12 + reach[i] + .34 * Math.sin(z * .9 + 1)
));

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
        const seam = THREE.MathUtils.smoothstep(f, 0, .28);
        const lip = THREE.MathUtils.smoothstep(f, .70, 1);
        const coast = THREE.MathUtils.smoothstep(z, 6.3, 9.8);
        // Keep soil below the west flagstones and east deck, including edge triangles.
        const rise = sign < 0 ? THREE.MathUtils.smoothstep(-x, 1.36, 2.46) : 1;
        const y = -.025 + rise * seam * (.18 + .12 * Math.sin(z * .75 + x * 1.2))
          - lip * .23 - coast * .24 - (skirt ? 1.25 : 0);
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
  const trunk = new THREE.CylinderGeometry(.035, .073, 1, 7);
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
  const westBed=yard.x-yard.width/2-.18;
  const deckX = 16.42, deckZ = 3.67;
  function nearDeck(x,z,r) {
    return Math.abs(x-deckX) < 1.6+r && Math.abs(z-deckZ) < 1.47+r;
  }
  for(let i=0;i<15;i++){
    const z=-7.15+i*.91;
    const x=13.12+1.27+.72*Math.sin(z*.32+.8);
    if(!nearDeck(x,z,.70))place(pebble,sandPath,x,.205,z,.64,.108,.45,.23*Math.sin(i));
    if(!nearDeck(x+.46,z+.36,.34))place(pebble,sandPath,x+.46,.17,z+.36,.32,.11,.30,i);
  }
  // Interpolate the same triangulated bank as the grass. Keep small shrubs rooted.
  function groundAt(x,z,sign) {
    const row=Math.max(0,Math.min(rowsZ.length-2,rowsZ.findIndex(v=>v>=z)-1));
    const t=(z-rowsZ[row])/(rowsZ[row+1]-rowsZ[row]);
    const attr=landscape.children[sign<0?0:1].geometry.attributes.position;
    const index=(column)=>row*14+column;
    const px=(i)=>THREE.MathUtils.lerp(attr.getX(index(i)),attr.getX(index(i)+14),t);
    let col=0;while(col<11 && sign*(x-px(col+1))>0)col++;
    const q=THREE.MathUtils.clamp((x-px(col))/(px(col+1)-px(col)),0,1);
    const i=index(col);
    return THREE.MathUtils.lerp(THREE.MathUtils.lerp(attr.getY(i),attr.getY(i+1),q),
      THREE.MathUtils.lerp(attr.getY(i+14),attr.getY(i+15),q),t);
  }
  function shrub(x,z,size,i,sign,bloom){
    if(sign<0 && (x+size>westBed || (x>-2.45 && (Math.abs(z-yard.gate)<1.03+size || Math.abs(z-yard.entry)<1.05+size))))return;
    if(sign>0 && nearDeck(x,z,size))return;
    const y=groundAt(x,z,sign)+size*.46;
    place(foliage,i%3?leaves:smallLeaves,x,y,z,size,size*.71,size*.81,i);
    if(bloom)for(let j=0;j<4;j++){
      const a=i+j*2.4, r=size*.48;
      place(flower,flowers[(i+j)%2],x+Math.cos(a)*r,y+size*.59,z+Math.sin(a)*r,.073,.042,.072,a);
    }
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

  // Keep taller greenery along the side boundaries, away from the sea-facing opening.
  for (const [x, z, height] of [[-5.0,-6.3,2.06],[-5.8,-2.8,2.30],[-4.9,1.6,1.90],
                                [18.3,-6.4,2.10],[19.0,-2.2,2.35],[18.0,1.4,1.78]]) {
    place(trunk, materials.walnut, x, .12 + height * .36, z, 1, height * .78, 1).castShadow = true;
    for (const [dx,dy,dz,w,h] of [[0,.75,0,.82,.72],[.43,.60,.12,.66,.59],[-.46,.66,-.20,.65,.55],[.10,.95,-.15,.60,.57]]) {
      place(foliage, dy > .7 ? smallLeaves : leaves, x + dx, .12 + height * dy, z + dz, w, h, w * .91, height).castShadow = true;
    }
  }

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
