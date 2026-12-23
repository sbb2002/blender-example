// 모든 표면이 같은 빛 계산을 쓴다: Blender에서 구운 햇빛 가시성(tSun) + 간접광(tAmb)
export const COMMON = /* glsl */`
uniform sampler2D tSun, tAmb, tHeight;
uniform vec3 uSunDir, uSunCol; uniform float uAmbTop, uExtent, uTime, uMirror;
vec2 mapUV(vec3 p) { return vec2(p.x + uExtent, uExtent - p.z) / (2. * uExtent); }
// 간접광 지도에는 HDRI 태양이 흐리게 섞여 있다. 하늘빛 수준에서 자르고, 그 몫은 uSunCol에 더했다(main.js SUN_GAIN)
vec3 ambientAt(vec2 uv) { vec3 a = texture2D(tAmb, uv).rgb; return min(a * a * uAmbTop, vec3(.74, .80, .92)); }
float ign(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(.06711056, .00583715)))); }
`;
const FINISH = /* glsl */`
vec3 haze(vec3 c, float d) { return uMirror > .5 ? c : /* 반사에 안개를 두 번 섞지 않는다 */ mix(c, vec3(.60, .50, .34), clamp((d - 8.) / 170., 0., 1.) * .17); }
`;
const OUT = /* glsl */`
#include <tonemapping_fragment>
#ifdef TONE_MAPPING
  gl_FragColor.rgb = grade(gl_FragColor.rgb);
#endif
#include <colorspace_fragment>
`;
// Blender의 "AgX - Medium High Contrast"에 맞춘 대비: 흰색과 검은색은 고정하고 중간만 S자로 (감마 2.2 공간)
const GRADE = /* glsl */`
vec3 grade(vec3 c) { c = pow(clamp(c, 0., 1.), vec3(.4545)); c = mix(c, c * c * (3. - 2. * c), .55) * .97; float l = dot(c, vec3(.2126, .7152, .0722)); return pow(max(mix(vec3(l), c, .92), 0.), vec3(2.2)); }
`;
const FRAG = COMMON + FINISH + GRADE;

export const object = {
  vertexShader: COMMON + /* glsl */`
uniform float uWind, uShift, uTreeH, uRange;
varying vec2 vUv; varying vec3 vN, vW, vAmb; varying float vVis, vDist;
void main() {
  vUv = vec2(uv.x, 1. - uv.y); /* glTF는 V가 위에서 시작 */ vec3 p = position; mat4 m = modelMatrix;
  #ifdef USE_INSTANCING
    m = m * instanceMatrix;
  #endif
  vec3 base = m[3].xyz; vDist = distance(base, cameraPosition);
  #ifdef PLANT
    p *= smoothstep(uRange, uRange * .8, vDist * (1. + 1.4 * fract(base.x * .731 + base.z * .317)));
  #endif
  vec4 w = m * vec4(p, 1.);
  float ph = base.x * .35 + base.z * .27, sway = uWind * max(p.y, 0.);
  w.x += sway * (sin(uTime * 1.3 + ph) + .5 * sin(uTime * 3.1 + ph * 2. + p.x * 3.)); w.z += sway * .6 * sin(uTime * 1.7 + ph * 1.4 + p.z * 3.);
  vec3 q = (uShift > 0. ? base : w.xyz) + vec3(uSunDir.x, 0., uSunDir.z) * uShift;
  vVis = textureLod(tSun, mapUV(q), uShift > 0. ? 2. : .5).r;
  vAmb = uShift > 0. ? max(ambientAt(mapUV(q)), vec3(.3, .31, .33)) : ambientAt(mapUV(w.xyz)); // 바위 밑의 그늘을 바위 자신에게 입히지 않는다
  #ifdef PIER
    vVis = 1.;
  #endif
  #ifdef PLANT
    vAmb *= mix(.5, 1.15, smoothstep(0., .3, p.y));
  #endif
  if (uTreeH > 0.) { float h = smoothstep(.3, .75, p.y / uTreeH); vVis = mix(vVis, .42, h); vAmb = mix(vAmb, vec3(.5, .53, .56), h * .8); }
  vN = normalize(mat3(m) * normal); vW = w.xyz;
  gl_Position = projectionMatrix * viewMatrix * w;
}`,
  fragmentShader: FRAG + /* glsl */`
uniform sampler2D map, nmap; uniform vec3 uTone; uniform float uTrans; uniform vec4 uFade;
varying vec2 vUv; varying vec3 vN, vW, vAmb; varying float vVis, vDist;
void main() {
  if (uMirror > .5 && vW.y < 0.) discard;
  // uFade = (나타나기 시작, 끝, 사라지기 시작, 끝) 거리: LOD 사이를 점묘로 섞는다
  float seen = smoothstep(uFade.x, uFade.y, vDist), gone = smoothstep(uFade.z, uFade.w, vDist), dz = ign(gl_FragCoord.xy);
  if (dz > seen || dz < gone) discard;
  vec4 t = texture2D(map, vUv); float a = 1.;
  #ifdef LEAF
    vec2 px = fwidth(vUv) * vec2(textureSize(map, 0)); float lod = max(0., log2(max(px.x, px.y)));
    a = t.a * (1. + lod * .28); a = clamp((a - .45) / max(fwidth(a), .0001) + .5, 0., 1.);
    if (a < .02 || (uMirror > .5 && a < .5)) discard;
  #endif
  vec3 N = normalize(vN); if (!gl_FrontFacing) N = -N;
  #ifdef NORMALMAP
    vec3 dp1 = dFdx(vW), dp2 = dFdy(vW); vec2 d1 = dFdx(vUv), d2 = dFdy(vUv);
    vec3 c2 = cross(dp2, N), c1 = cross(N, dp1), T = c2 * d1.x + c1 * d2.x, B = c2 * d1.y + c1 * d2.y;
    vec3 n = texture2D(nmap, vUv).xyz * 2. - 1.; float k = inversesqrt(max(max(dot(T, T), dot(B, B)), 1e-20));
    N = normalize(T * k * n.x + B * k * n.y + N * n.z);
  #endif
  float nl = dot(N, uSunDir);
  vec3 alb = t.rgb * uTone, c = alb * (uSunCol * vVis * max(nl, 0.) + vAmb * (.75 + .25 * N.y));
  c += alb * vec3(1.05, 1.12, .7) * uSunCol * vVis * uTrans * max(-nl, 0.);
  gl_FragColor = vec4(haze(c, distance(vW, cameraPosition)), a);
  ${OUT}
}`,
};

export const impostor = {
  vertexShader: COMMON + /* glsl */`
attribute vec4 aPos; attribute float aYaw; // aPos = 위치 + 크기
uniform vec3 uSize; uniform float uViews;
varying vec3 vUvA, vW, vAmb; varying vec2 vUvB; varying float vVis, vDist, vYaw;
void main() {
  vec2 d = normalize(cameraPosition.xz - aPos.xz + 1e-4); vDist = distance(aPos.xyz, cameraPosition);
  vec3 right = vec3(d.y, 0., -d.x);
  vec3 w = aPos.xyz + (right * position.x * uSize.x + vec3(0., 1., 0.) * (uv.y * uSize.y + uSize.z)) * aPos.w;
  // 카메라 방향을 나무 기준 각도로 바꿔 가까운 두 방향의 사진을 고른다
  float th = atan(d.x, d.y) - aYaw, i = mod(th / 6.2831853 * uViews + uViews, uViews), a = floor(i);
  vUvA = vec3((a + uv.x) / uViews, uv.y, fract(i)); vUvB = vec2((mod(a + 1., uViews) + uv.x) / uViews, uv.y); vYaw = aYaw;
  float h = smoothstep(.3, .75, uv.y);
  vVis = mix(textureLod(tSun, mapUV(aPos.xyz + vec3(uSunDir.x, 0., uSunDir.z) * 1.4), 2.).r, .42, h);
  vAmb = mix(ambientAt(mapUV(aPos.xyz)), vec3(.5, .53, .56), h * .8);
  vW = w; gl_Position = projectionMatrix * viewMatrix * vec4(w, 1.);
}`,
  fragmentShader: FRAG + /* glsl */`
uniform sampler2D map, nmap; uniform vec3 uTone; uniform float uTrans; uniform vec4 uFade;
varying vec3 vUvA, vW, vAmb; varying vec2 vUvB; varying float vVis, vDist, vYaw;
void main() {
  if (uMirror > .5 && vW.y < 0.) discard;
  float dz = ign(gl_FragCoord.xy); if (uMirror < .5 && dz > smoothstep(uFade.x, uFade.y, vDist)) discard;
  vec2 u = ign(gl_FragCoord.yx + 17.) < smoothstep(.4, .6, vUvA.z) ? vUvB : vUvA.xy;
  vec2 gx = dFdx(vUvA.xy), gy = dFdy(vUvA.xy); vec2 sz = vec2(textureSize(map, 0)); float lod = max(0., log2(max(length(gx * sz), length(gy * sz))));
  vec4 t = textureLod(map, u, lod);
  float a = clamp((t.a * (1. + lod * .22) - .42) * 3. + .5, 0., 1.); if (a < .05 || (uMirror > .5 && a < .5)) discard;
  vec3 n = textureLod(nmap, u, lod).xyz * 2. - 1.; n = vec3(n.x, n.z, -n.y);  // Blender 축 -> three 축
  float s = sin(vYaw), k = cos(vYaw); n = normalize(vec3(k * n.x + s * n.z, n.y, -s * n.x + k * n.z));
  float nl = dot(n, uSunDir), leaf = smoothstep(.0, .05, t.g - t.r * .95);
  vec3 alb = t.rgb * uTone, c = alb * (uSunCol * vVis * max(nl, 0.) + vAmb * (.75 + .25 * n.y));
  c += alb * vec3(1.05, 1.12, .7) * uSunCol * vVis * uTrans * leaf * max(-nl, 0.);
  gl_FragColor = vec4(haze(c, distance(vW, cameraPosition)), a);
  ${OUT}
}`,
};

export const terrain = {
  vertexShader: /* glsl */`varying vec3 vW, vN; void main() { vW = position; vN = normal; gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.); }`,
  fragmentShader: FRAG + /* glsl */`
uniform sampler2D tSplat, d0, d1, d2, d3, n0, n1, n2, n3; uniform vec3 tone[4]; uniform float rep[4];
varying vec3 vW, vN;
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float vnoise(vec2 p) { vec2 i = floor(p), f = fract(p); f *= f * (3. - 2. * f); return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + 1.), f.x), f.y); }
const mat2 R = mat2(.4536, .8912, -.8912, .4536);
void main() {
  if (uMirror > .5 && vW.y < -.25) discard;
  vec2 g = vec2(vW.x, -vW.z) / 2.4, m = mapUV(vW); vec3 s = texture2D(tSplat, m).rgb; float d = distance(vW, cameraPosition);
  // 화면 대부분을 덮는 재질이라 필요한 층만 읽는다. 분기 안에서는 미분이 정의되지 않아 textureGrad를 쓴다
  vec2 gx = dFdx(g), gy = dFdy(g); bool close = d < 26. && uMirror < .5; vec3 c = vec3(0.), n = vec3(0.); float w0 = (1. - s.r) * (1. - s.g) * (1. - s.b), w1 = s.r * (1. - s.g) * (1. - s.b), w2 = s.g * (1. - s.b);
  float b = close ? smoothstep(.35, .65, vnoise(g * .9)) * smoothstep(26., 16., d) : 0.; // 반복 무늬를 깨는 얼룩
  #define LAYER(i, w, D, NM) if (w > .02) { float k = rep[i]; vec3 t = textureGrad(D, g * k, gx * k, gy * k).rgb; if (b > .02) t = mix(t, textureGrad(D, R * g * k * .63, R * gx * k * .63, R * gy * k * .63).rgb, b); c += w * t * tone[i]; if (close) n += w * (textureGrad(NM, g * k, gx * k, gy * k).xyz * 2. - 1.); }
  LAYER(0, w0, d0, n0) LAYER(1, w1, d1, n1) LAYER(2, w2, d2, n2) LAYER(3, s.b, d3, n3)
  n *= smoothstep(26., 16., d);
  float wet = .35 * smoothstep(.09, .0, vW.y) + .6 * smoothstep(-.05, -1.2, vW.y); c = mix(c, vec3(.05, .05, .028), wet);
  vec3 N = normalize(normalize(vN) + vec3(n.x, 0., -n.y) * 1.3);
  float vis = texture2D(tSun, m).r;
  c *= uSunCol * vis * max(dot(N, uSunDir), 0.) + ambientAt(m) * (.6 + .4 * N.y);
  gl_FragColor = vec4(haze(c, d), 1.);
  ${OUT}
}`,
};

export const water = {
  vertexShader: /* glsl */`varying vec3 vW; void main() { vW = (modelMatrix * vec4(position, 1.)).xyz; gl_Position = projectionMatrix * viewMatrix * vec4(vW, 1.); }`,
  fragmentShader: FRAG + /* glsl */`
uniform sampler2D tReflect, tRipple; uniform mat4 uReflect; varying vec3 vW;
void main() {
  float depth = -texture2D(tHeight, mapUV(vW)).r; if (depth < 0.) discard;
  vec3 V = cameraPosition - vW; float d = length(V); V /= d; vec2 p = vW.xz;
  vec2 r = texture2D(tRipple, p * .055 + uTime * vec2(.006, .004)).rg + texture2D(tRipple, p.yx * .17 - uTime * vec2(.009, .013)).rg * .6 + texture2D(tRipple, p * .6 + uTime * vec2(.03, .02)).rg * .22 - .91;
  r *= smoothstep(.0, .5, depth) * .75 + .25; vec3 N = normalize(vec3(r.x * .07, 1., r.y * .07));
  vec4 q = uReflect * vec4(vW, 1.); vec2 u = q.xy / q.w + N.xz * vec2(.2, .8) * min(1., 9. / d + .25);
  vec3 refl = texture2D(tReflect, clamp(u, .002, .998)).rgb;
  float F = .02 + .98 * pow(1. - max(dot(N, V), 0.), 5.);
  float vis = textureLod(tSun, mapUV(vW), 2.).r; vec3 amb = ambientAt(mapUV(vW));
  vec3 bed = mix(vec3(.05, .048, .034), vec3(.006, .008, .004), smoothstep(.0, .35, depth)) * (uSunCol * vis * uSunDir.y + amb) * exp(-vec3(2.4, 1.9, 2.8) * depth);
  vec3 c = mix(bed, refl, F);
  gl_FragColor = vec4(haze(c, d), smoothstep(0., .07, depth));
  ${OUT}
}`,
};

export const sky = {
  vertexShader: /* glsl */`varying vec3 vD; void main() { vD = position; vec4 p = projectionMatrix * vec4(mat3(viewMatrix) * position, 1.); gl_Position = p.xyww; }`,
  fragmentShader: FRAG + /* glsl */`
uniform sampler2D map; varying vec3 vD;
void main() {
  vec3 d = normalize(vD); vec3 c = textureLod(map, vec2(atan(d.z, d.x) / 6.2831853 + .5, asin(d.y) / 3.14159265 + .5), 0.).rgb;
  gl_FragColor = vec4(haze(c * (uMirror > .5 ? 2. : 1.3), 1000.), 1.);
  ${OUT}
}`,
};
