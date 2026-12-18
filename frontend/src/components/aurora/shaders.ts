/**
 * GLSL do núcleo AURORA — portado 1:1 do protótipo 001 · Esfera holográfica.
 * Único acréscimo: `uGain` (ganho global de alpha) e `uMinPoint`, que compensam
 * a densidade de pontos quando o orbe é renderizado pequeno (HUD).
 */

/** Simplex noise 3D (Ashima Arts / Stefan Gustavson, MIT). */
const SNOISE = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0); const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy)); vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz); vec3 l=1.0-g; vec3 i1=min(g.xyz,l.zxy); vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx; vec3 x2=x0-i2+C.yyy; vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857; vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z); vec4 x_=floor(j*ns.z); vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy; vec4 y=y_*ns.x+ns.yyyy; vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy); vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0; vec4 s1=floor(b1)*2.0+1.0; vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy; vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x); vec3 p1=vec3(a0.zw,h.y); vec3 p2=vec3(a1.xy,h.z); vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x; p1*=norm.y; p2*=norm.z; p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0); m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}`;

/** Deslocamento compartilhado por pontos e wireframe. */
const DISPLACE = /* glsl */ `
uniform float uT, uLevel, uAmp, uFreq, uMorph, uSwirl, uRipple, uPulse, uBreath;
uniform float uBands[16];
varying float vDisp; varying float vFres; varying float vDepth; varying float vY;
${SNOISE}
vec3 displaced(vec3 pos){
  vec3 dir = normalize(pos);
  float tw = uSwirl * 1.3 * sin(dir.y*3.0 + uT*1.6);               // torção (thinking)
  float c = cos(tw), s = sin(tw);
  vec3 q = vec3(c*dir.x - s*dir.z, dir.y, s*dir.x + c*dir.z);
  float n  = snoise(q*uFreq + vec3(0.0, uT*0.35, uT*0.2));
  float n2 = snoise(q*uFreq*2.3 + vec3(uT*0.55, -uT*0.3, 0.0));
  float lon = atan(dir.z, dir.x);
  float bi = abs(lon)/3.14159265*15.0;
  int i0 = int(floor(bi)); int i1 = int(min(float(i0+1), 15.0));
  float band = mix(uBands[i0], uBands[i1], fract(bi));
  vec3 vdir = normalize(normalMatrix * dir);
  float th = acos(clamp(abs(vdir.z), 0.0, 1.0));
  float edge = th / 1.5707963;
  float disp = n * uAmp * (1.0 + uLevel*2.4) + n2 * uMorph * 0.07
    + band * (0.06 + 0.32*uPulse + 0.14*uRipple)
    + uRipple * edge*edge * (0.03 + 0.13*uLevel) * sin(th*9.0 + uT*7.0)   // ondulação vinda da borda
    + uPulse * (0.015 + 0.1*uLevel) * sin(th*6.0 - uT*9.0)                // pulsos radiais
    + uBreath * sin(uT*1.4) + uLevel*0.1;
  vDisp = disp; vFres = edge; vDepth = vdir.z; vY = q.y + n*0.35;
  return dir * (1.0 + disp);
}`;

const FRAG_COMMON = /* glsl */ `
uniform vec3 uA, uB, uC; uniform float uLevel, uT, uGain;
varying float vDisp; varying float vFres; varying float vDepth; varying float vY;
vec3 holo(){
  float k = 0.5 + 0.5*sin(vY*2.6 + uT*0.4);
  vec3 col = mix(uA, uB, smoothstep(0.15, 0.85, k));
  col = mix(col, uC, vFres*vFres*0.55);
  col *= 0.85 + 2.2*max(vDisp, 0.0);
  return mix(col, vec3(1.0), smoothstep(0.25, 0.55, vDisp)*0.22);
}`;

export const POINTS_VERTEX = /* glsl */ `${DISPLACE}
uniform float uPR, uSize, uMinPoint;
void main(){
  vec3 p = displaced(position); vec4 mv = modelViewMatrix*vec4(p,1.0);
  gl_Position = projectionMatrix*mv;
  gl_PointSize = max(uMinPoint*uPR, uSize*uPR*(1.0 + max(vDisp,0.0)*2.0)*(6.0 / -mv.z));
}`;

export const POINTS_FRAGMENT = /* glsl */ `${FRAG_COMMON}
void main(){
  float d = length(gl_PointCoord-0.5); float a = smoothstep(0.5, 0.05, d);
  float depthA = 0.18 + 0.82*smoothstep(-0.7, 0.9, vDepth);
  float al = a*depthA*(0.30 + 0.22*vFres + uLevel*0.35)*uGain;
  gl_FragColor = vec4(holo(), al);
}`;

export const WIRE_VERTEX = /* glsl */ `${DISPLACE}
void main(){ vec3 p = displaced(position*1.002); gl_Position = projectionMatrix*modelViewMatrix*vec4(p,1.0); }`;

export const WIRE_FRAGMENT = /* glsl */ `${FRAG_COMMON}
void main(){
  float depthA = 0.06 + 0.94*smoothstep(-0.5, 0.9, vDepth);
  float al = depthA*(0.05 + 0.12*vFres*vFres + uLevel*0.08)*uGain;
  gl_FragColor = vec4(holo(), al);
}`;

export const CORE_VERTEX = /* glsl */ `
varying vec3 vN; varying vec3 vV;
void main(){
  vec4 mv = modelViewMatrix*vec4(position,1.0);
  vN = normalize(normalMatrix*normal); vV = normalize(-mv.xyz);
  gl_Position = projectionMatrix*mv;
}`;

export const CORE_FRAGMENT = /* glsl */ `
uniform vec3 uA, uC; uniform float uInt; varying vec3 vN; varying vec3 vV;
void main(){
  float f = 1.0 - abs(dot(vN, vV)); float c = pow(1.0 - f, 2.2);
  vec3 col = mix(uC, uA, c) * c * 0.32 * uInt;
  // Alpha = maior canal: o blend aditivo soma cor*alpha e o framebuffer premultiplicado
  // precisa de cor <= alpha, sem cobrir o fundo com um disco opaco (alpha 1).
  float m = max(max(col.r, col.g), max(col.b, 1e-4));
  gl_FragColor = vec4(col / m, min(m, 1.0));
}`;
