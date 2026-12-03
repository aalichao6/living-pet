// Use the same limiting colour for the water column, sea floor and underside
// of waves. This removes artificial horizons at the far edge of the geometry.
export const scattering=`
  vec3 scattered(vec3 d){
    float glow=smoothstep(-.23,.39,d.y);
    float clear=.5+.5*sin(14.*d.x+4.*d.y+sin(d.x*12.)*.7);
    return mix(vec3(.009,.100,.154),vec3(.063,.316,.355),glow*(.71+.29*clear));
  }
`;
export const shelfGL=`
  float shelf(vec2 p){
    vec2 left=(p-vec2(3.95,18.25))/vec2(2.4,3.25),right=(p-vec2(12.95,17.9))/vec2(2.05,3.05);
    return 2.45*exp(-dot(left,left))+2.15*exp(-dot(right,right));
  }
`;
export function ledges(x,z) {
  const mound=(cx,cz,rx,rz)=>Math.exp(-(((x-cx)/rx)**2+((z-cz)/rz)**2));
  return 2.45*mound(3.95,18.25,2.4,3.25)+2.15*mound(12.95,17.9,2.05,3.05);
}
