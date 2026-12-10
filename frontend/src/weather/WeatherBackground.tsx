import { useEffect, useRef, useState } from 'react';
import {
  getSectionAtmosphere,
  type AppSection,
  type TimeOfDay,
  type WeatherMood,
  type WeatherScene,
} from './weatherScene';

type Palette = {
  skyTop: [number, number, number];
  skyHorizon: [number, number, number];
  cloudLit: [number, number, number];
  cloudShadow: [number, number, number];
  rainTint: [number, number, number];
};

const TIME_PALETTES: Record<TimeOfDay, Record<WeatherMood, Palette>> = {
  day: {
    clear: {
      skyTop: [0.22, 0.62, 0.96],
      skyHorizon: [0.74, 0.90, 1.0],
      cloudLit: [1.0, 1.0, 1.0],
      cloudShadow: [0.60, 0.80, 0.96],
      rainTint: [0.72, 0.88, 0.98],
    },
    cloudy: {
      skyTop: [0.09, 0.13, 0.17],
      skyHorizon: [0.19, 0.25, 0.29],
      cloudLit: [0.30, 0.37, 0.42],
      cloudShadow: [0.07, 0.10, 0.13],
      rainTint: [0.62, 0.74, 0.82],
    },
    rain: {
      skyTop: [0.08, 0.14, 0.18],
      skyHorizon: [0.18, 0.26, 0.30],
      cloudLit: [0.28, 0.37, 0.41],
      cloudShadow: [0.07, 0.11, 0.14],
      rainTint: [0.72, 0.86, 0.92],
    },
    storm: {
      skyTop: [0.04, 0.07, 0.11],
      skyHorizon: [0.11, 0.16, 0.21],
      cloudLit: [0.21, 0.27, 0.34],
      cloudShadow: [0.03, 0.05, 0.08],
      rainTint: [0.78, 0.90, 0.98],
    },
  },
  twilight: {
    clear: {
      skyTop: [0.12, 0.22, 0.46],
      skyHorizon: [0.66, 0.45, 0.52],
      cloudLit: [0.92, 0.72, 0.68],
      cloudShadow: [0.26, 0.24, 0.38],
      rainTint: [0.76, 0.80, 0.92],
    },
    cloudy: {
      skyTop: [0.06, 0.09, 0.15],
      skyHorizon: [0.18, 0.17, 0.24],
      cloudLit: [0.28, 0.26, 0.35],
      cloudShadow: [0.06, 0.07, 0.11],
      rainTint: [0.64, 0.72, 0.84],
    },
    rain: {
      skyTop: [0.05, 0.09, 0.16],
      skyHorizon: [0.14, 0.18, 0.26],
      cloudLit: [0.24, 0.28, 0.36],
      cloudShadow: [0.05, 0.07, 0.12],
      rainTint: [0.70, 0.82, 0.92],
    },
    storm: {
      skyTop: [0.03, 0.05, 0.10],
      skyHorizon: [0.09, 0.12, 0.19],
      cloudLit: [0.18, 0.21, 0.30],
      cloudShadow: [0.02, 0.04, 0.07],
      rainTint: [0.76, 0.88, 0.98],
    },
  },
  night: {
    clear: {
      skyTop: [0.02, 0.06, 0.16],
      skyHorizon: [0.07, 0.16, 0.32],
      cloudLit: [0.24, 0.34, 0.50],
      cloudShadow: [0.04, 0.08, 0.16],
      rainTint: [0.70, 0.84, 0.98],
    },
    cloudy: {
      skyTop: [0.02, 0.03, 0.06],
      skyHorizon: [0.06, 0.09, 0.13],
      cloudLit: [0.14, 0.18, 0.24],
      cloudShadow: [0.02, 0.03, 0.05],
      rainTint: [0.58, 0.68, 0.80],
    },
    rain: {
      skyTop: [0.02, 0.04, 0.09],
      skyHorizon: [0.05, 0.10, 0.18],
      cloudLit: [0.13, 0.19, 0.27],
      cloudShadow: [0.02, 0.04, 0.08],
      rainTint: [0.68, 0.82, 0.95],
    },
    storm: {
      skyTop: [0.01, 0.02, 0.05],
      skyHorizon: [0.03, 0.06, 0.12],
      cloudLit: [0.10, 0.14, 0.22],
      cloudShadow: [0.01, 0.02, 0.04],
      rainTint: [0.76, 0.88, 1.0],
    },
  },
};

const SKY_VERT = `#version 300 es
in vec2 a_pos;
out vec2 v_uv;
void main() {
  v_uv = a_pos * 0.5 + 0.5;
  gl_Position = vec4(a_pos, 0.0, 1.0);
}
`;

const SKY_FRAG = `#version 300 es
precision highp float;

in vec2 v_uv;
out vec4 outColor;

uniform vec2 u_res;
uniform float u_time;
uniform float u_cover;
uniform float u_sun;
uniform float u_moon;
uniform float u_stars;
uniform float u_flash;
uniform float u_flashX;
uniform float u_flashSeed;
uniform vec2 u_sunPos;
uniform vec2 u_moonPos;
uniform vec2 u_cloudOffset;
uniform vec3 u_skyTop;
uniform vec3 u_skyHorizon;
uniform vec3 u_cloudLit;
uniform vec3 u_cloudShadow;

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(hash(i + vec2(0.0, 0.0)), hash(i + vec2(1.0, 0.0)), u.x),
    mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),
    u.y
  );
}

float fbm(vec2 p) {
  float v = 0.0;
  float a = 0.52;
  mat2 rot = mat2(0.80, 0.60, -0.60, 0.80);
  for (int i = 0; i < 5; i++) {
    v += a * noise(p);
    p = rot * p * 2.04 + vec2(13.7, 7.3);
    a *= 0.5;
  }
  return v;
}

float starLayer(vec2 uv, float scale, float time) {
  vec2 gv = fract(uv * scale) - 0.5;
  vec2 id = floor(uv * scale);
  float rnd = hash(id);
  if (rnd < 0.88) return 0.0;
  vec2 offset = vec2(hash(id + 11.3), hash(id + 27.9)) - 0.5;
  float d = length(gv - offset * 0.65);
  float twinkle = 0.55 + 0.45 * sin(time * (1.4 + rnd * 3.0) + rnd * 40.0);
  float size = mix(0.035, 0.075, fract(rnd * 17.3));
  return smoothstep(size, 0.0, d) * twinkle;
}

void main() {
  vec2 p = (gl_FragCoord.xy - 0.5 * u_res) / max(u_res.y, 1.0);
  float horizon = clamp(v_uv.y, 0.0, 1.0);
  vec3 col = mix(u_skyHorizon, u_skyTop, pow(horizon, 0.72));

  // Subtle atmospheric lighting tilt toward active sun / moon
  vec2 lightAnchor = u_moon > u_sun ? u_moonPos : u_sunPos;
  float lightScatter = exp(-length(p - lightAnchor) * 1.35);
  col += (u_sun * vec3(0.09, 0.08, 0.04) + u_moon * vec3(0.04, 0.07, 0.14)) * lightScatter;

  // Restrained twinkling starfield for nighttime & twilight skies
  if (u_stars > 0.01) {
    float skyMask = smoothstep(0.08, 0.60, v_uv.y);
    float s1 = starLayer(p + vec2(u_time * 0.0012, 0.0), 26.0, u_time);
    float s2 = starLayer(p + vec2(-u_time * 0.0008, 4.2), 46.0, u_time * 1.15);
    vec3 starCol = vec3(0.86, 0.93, 1.0) * (s1 * 0.78 + s2 * 0.42);
    col += u_stars * skyMask * starCol;
  }

  // Glowing Moon for nighttime sky (shifts smoothly on section navigation)
  if (u_moon > 0.01) {
    vec2 md = p - u_moonPos;
    float moonDist = length(md);
    float disc = smoothstep(0.058, 0.053, moonDist);
    // Subtle crescent shadow + lunar surface texture
    float crescentCut = smoothstep(0.052, 0.044, length(md - vec2(0.022, 0.014)));
    float maria = 0.85 + 0.15 * fbm(md * 28.0 + vec2(2.1, 5.4));
    float moonFace = clamp(disc * (1.0 - crescentCut * 0.78), 0.0, 1.0) * maria;
    float moonHalo = exp(-moonDist * 4.6) * 0.30 + exp(-moonDist * 1.7) * 0.11;
    col += u_moon * (vec3(0.92, 0.96, 1.0) * moonFace * 0.96 + vec3(0.45, 0.70, 0.98) * moonHalo);
  }

  // Sunshine & radial sunbeams for daytime / twilight sky (shifts smoothly on section navigation)
  if (u_sun > 0.01) {
    vec2 sunDelta = p - u_sunPos;
    float sunDist = length(sunDelta);
    float angle = atan(sunDelta.y, sunDelta.x);
    float rays = 0.84 + 0.16 * sin(angle * 7.0 + u_time * 0.28) * cos(angle * 4.0 - u_time * 0.18);
    float core = smoothstep(0.085, 0.018, sunDist);
    float innerHalo = exp(-sunDist * 5.0) * rays;
    float outerGlow = exp(-sunDist * 1.75);
    col += u_sun * (
      vec3(1.0, 0.97, 0.84) * core * 0.96 +
      vec3(1.0, 0.92, 0.70) * innerHalo * 0.45 +
      vec3(0.95, 0.96, 0.88) * outerGlow * 0.22
    );
  }

  // 3D perspective cloud planes at three depth layers with navigation parallax
  float elev = max(v_uv.y + 0.14, 0.08);
  vec3 ray = normalize(vec3(p.x, elev, 1.25));

  float threshold = mix(0.58, 0.22, u_cover);
  vec3 accum = col;
  vec2 shadeDir = normalize(lightAnchor - vec2(0.0, 0.12) + vec2(0.001, 0.08)) * 0.11;

  for (int layer = 0; layer < 3; layer++) {
    float fl = float(layer);
    float speed = (0.048 - fl * 0.012) * (1.0 + u_cover * 0.70);
    float parallax = 1.0 + fl * 0.44;
    vec2 planeUv = ray.xz / max(ray.y, 0.16) * (0.52 + fl * 0.24);
    planeUv += vec2(u_time * speed, u_time * speed * 0.30 + fl * 4.1);
    planeUv += u_cloudOffset * parallax;

    float d = fbm(planeUv);
    float density = smoothstep(threshold, threshold + 0.32, d);
    // Volumetric self-shadowing offset toward active sun/moon
    float dLit = fbm(planeUv + shadeDir);
    float shade = clamp((d - dLit) * 2.5 + 0.58, 0.0, 1.0);

    vec3 cloudCol = mix(u_cloudShadow, u_cloudLit, shade);
    if (u_sun > 0.01) {
      cloudCol += u_sun * vec3(0.10, 0.09, 0.04) * shade;
    }
    if (u_moon > 0.01) {
      cloudCol += u_moon * vec3(0.08, 0.11, 0.18) * shade;
    }

    // Localized lightning illumination inside storm clouds
    float strikeDist = length(p - vec2(u_flashX, 0.24));
    float cloudFlash = exp(-strikeDist * 2.2) * u_flash;
    cloudCol += cloudFlash * vec3(0.75, 0.86, 1.0) * (0.55 + 0.45 * shade);

    float horizonFade = smoothstep(0.0, 0.28, v_uv.y + 0.06);
    float layerOpacity = mix(0.72, 0.86, u_cover) * (1.0 - fl * 0.16);
    float alpha = density * layerOpacity * horizonFade;
    accum = mix(accum, cloudCol, clamp(alpha, 0.0, 0.94));
  }

  // Branching 3D lightning bolt during heavy rain / storm
  if (u_flash > 0.02) {
    float boltY = clamp((0.46 - p.y) / 0.82, 0.0, 1.0);
    float jitter = (fbm(vec2(p.y * 5.5 + u_flashSeed, u_flashSeed * 1.7)) - 0.5) * 0.22;
    float boltX = u_flashX + jitter * smoothstep(0.0, 0.25, boltY);
    float inSpan = step(-0.34, p.y) * step(p.y, 0.46);
    float distMain = abs(p.x - boltX) + (1.0 - inSpan) * 10.0;

    // Secondary fork
    float forkStart = smoothstep(0.32, 0.65, boltY);
    float forkX = boltX + forkStart * (0.14 + (noise(vec2(p.y * 8.0, u_flashSeed)) - 0.5) * 0.07);
    float inFork = step(-0.22, p.y) * step(p.y, 0.18);
    float distFork = abs(p.x - forkX) + (1.0 - inFork) * 10.0;

    float boltGlow = smoothstep(0.008, 0.0, distMain) * 1.4 + exp(-distMain * 34.0) * 0.85
                   + smoothstep(0.005, 0.0, distFork) * 0.9 + exp(-distFork * 48.0) * 0.50;
    accum += u_flash * boltGlow * vec3(0.82, 0.91, 1.0);
  }

  // Subtle atmospheric vignette for depth
  float vig = smoothstep(1.38, 0.25, length(p * vec2(0.75, 1.0)));
  accum *= mix(0.86, 1.0, vig);
  accum += u_flash * vec3(0.10, 0.14, 0.22);

  outColor = vec4(accum, 1.0);
}
`;

const RAIN_VERT = `#version 300 es
in vec2 a_quad;
in vec4 a_drop; // x, yOffset, z (depth 0.18..1.0), seed

uniform float u_time;
uniform float u_aspect;
uniform float u_intensity;
uniform float u_wind;

out vec2 v_quad;
out float v_depth;

void main() {
  float z = a_drop.z;
  float invZ = 1.0 / z;
  float speed = (1.65 + 1.35 * u_intensity) * (0.65 + 0.55 * invZ);

  float y = 1.25 - mod(a_drop.y + u_time * speed, 2.5);
  float x = a_drop.x + (1.25 - y) * u_wind * 0.22;
  x = mod(x + 1.4, 2.8) - 1.4;

  // Perspective projection
  float px = x * invZ * 0.55 / max(u_aspect, 0.5);
  float py = y * invZ * 0.55;

  float width = (0.0014 + 0.0012 * u_intensity) * invZ;
  float length = (0.036 + 0.048 * u_intensity) * invZ;

  vec2 tangent = normalize(vec2(-u_wind * 0.22, -1.0));
  vec2 normal = vec2(-tangent.y, tangent.x);

  vec2 offset = normal * (a_quad.x * width) + tangent * (a_quad.y * length);
  gl_Position = vec4(px + offset.x, py + offset.y, 0.0, 1.0);

  v_quad = a_quad;
  v_depth = clamp(1.0 - (z - 0.18) / 0.82, 0.0, 1.0);
}
`;

const RAIN_FRAG = `#version 300 es
precision highp float;

in vec2 v_quad;
in float v_depth;
out vec4 outColor;

uniform vec3 u_rainTint;
uniform float u_intensity;

void main() {
  float edgeX = 1.0 - smoothstep(0.15, 1.0, abs(v_quad.x));
  float edgeY = smoothstep(-1.0, 0.2, v_quad.y) * (1.0 - smoothstep(0.65, 1.0, v_quad.y));
  float alpha = edgeX * edgeY * (0.16 + 0.42 * v_depth) * (0.45 + 0.55 * u_intensity);
  outColor = vec4(u_rainTint, alpha);
}
`;

const MAX_DROPS = 900;

function compileShader(gl: WebGL2RenderingContext, type: number, src: string): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, src);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

function createProgram(gl: WebGL2RenderingContext, vertSrc: string, fragSrc: string): WebGLProgram | null {
  const vs = compileShader(gl, gl.VERTEX_SHADER, vertSrc);
  const fs = compileShader(gl, gl.FRAGMENT_SHADER, fragSrc);
  if (!vs || !fs) return null;
  const prog = gl.createProgram();
  if (!prog) return null;
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    gl.deleteProgram(prog);
    return null;
  }
  return prog;
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

function lerpColor(out: [number, number, number], target: [number, number, number], t: number) {
  out[0] = lerp(out[0], target[0], t);
  out[1] = lerp(out[1], target[1], t);
  out[2] = lerp(out[2], target[2], t);
}

export function WeatherBackground({
  scene,
  timeOfDay,
  section = 'dashboard',
}: {
  scene: WeatherScene;
  timeOfDay: TimeOfDay;
  section?: AppSection;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const redrawRef = useRef<(() => void) | null>(null);
  const targetRef = useRef({ scene, timeOfDay, section });
  targetRef.current = { scene, timeOfDay, section };
  const [webglFallback, setWebglFallback] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.weather = scene.mood;
    document.documentElement.dataset.time = timeOfDay;
    document.documentElement.dataset.section = section;
    redrawRef.current?.();
  }, [scene.mood, scene.cloudCover, scene.rainIntensity, timeOfDay, section]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    let gl: WebGL2RenderingContext | null = null;
    try {
      gl = canvas.getContext('webgl2', { alpha: false, antialias: false, powerPreference: 'low-power' });
    } catch {
      gl = null;
    }
    if (!gl) {
      setWebglFallback(true);
      return;
    }

    const skyProg = createProgram(gl, SKY_VERT, SKY_FRAG);
    const rainProg = createProgram(gl, RAIN_VERT, RAIN_FRAG);
    if (!skyProg || !rainProg) {
      setWebglFallback(true);
      return;
    }

    // Fullscreen quad for sky
    const skyVao = gl.createVertexArray();
    const skyBuf = gl.createBuffer();
    gl.bindVertexArray(skyVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, skyBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const skyPosLoc = gl.getAttribLocation(skyProg, 'a_pos');
    gl.enableVertexAttribArray(skyPosLoc);
    gl.vertexAttribPointer(skyPosLoc, 2, gl.FLOAT, false, 0, 0);

    // Instanced 3D rain streaks
    const rainVao = gl.createVertexArray();
    const quadBuf = gl.createBuffer();
    const dropBuf = gl.createBuffer();
    gl.bindVertexArray(rainVao);

    gl.bindBuffer(gl.ARRAY_BUFFER, quadBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const quadLoc = gl.getAttribLocation(rainProg, 'a_quad');
    gl.enableVertexAttribArray(quadLoc);
    gl.vertexAttribPointer(quadLoc, 2, gl.FLOAT, false, 0, 0);

    const drops = new Float32Array(MAX_DROPS * 4);
    for (let i = 0; i < MAX_DROPS; i++) {
      drops[i * 4] = (Math.random() * 2 - 1) * 1.4;
      drops[i * 4 + 1] = Math.random() * 2.5;
      drops[i * 4 + 2] = 0.18 + Math.random() * 0.82;
      drops[i * 4 + 3] = Math.random();
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, dropBuf);
    gl.bufferData(gl.ARRAY_BUFFER, drops, gl.STATIC_DRAW);
    const dropLoc = gl.getAttribLocation(rainProg, 'a_drop');
    gl.enableVertexAttribArray(dropLoc);
    gl.vertexAttribPointer(dropLoc, 4, gl.FLOAT, false, 0, 0);
    gl.vertexAttribDivisor(dropLoc, 1);

    gl.bindVertexArray(null);

    const skyUniforms = {
      res: gl.getUniformLocation(skyProg, 'u_res'),
      time: gl.getUniformLocation(skyProg, 'u_time'),
      cover: gl.getUniformLocation(skyProg, 'u_cover'),
      sun: gl.getUniformLocation(skyProg, 'u_sun'),
      moon: gl.getUniformLocation(skyProg, 'u_moon'),
      stars: gl.getUniformLocation(skyProg, 'u_stars'),
      flash: gl.getUniformLocation(skyProg, 'u_flash'),
      flashX: gl.getUniformLocation(skyProg, 'u_flashX'),
      flashSeed: gl.getUniformLocation(skyProg, 'u_flashSeed'),
      sunPos: gl.getUniformLocation(skyProg, 'u_sunPos'),
      moonPos: gl.getUniformLocation(skyProg, 'u_moonPos'),
      cloudOffset: gl.getUniformLocation(skyProg, 'u_cloudOffset'),
      skyTop: gl.getUniformLocation(skyProg, 'u_skyTop'),
      skyHorizon: gl.getUniformLocation(skyProg, 'u_skyHorizon'),
      cloudLit: gl.getUniformLocation(skyProg, 'u_cloudLit'),
      cloudShadow: gl.getUniformLocation(skyProg, 'u_cloudShadow'),
    };
    const rainUniforms = {
      time: gl.getUniformLocation(rainProg, 'u_time'),
      aspect: gl.getUniformLocation(rainProg, 'u_aspect'),
      intensity: gl.getUniformLocation(rainProg, 'u_intensity'),
      wind: gl.getUniformLocation(rainProg, 'u_wind'),
      rainTint: gl.getUniformLocation(rainProg, 'u_rainTint'),
    };

    const initialTod = targetRef.current.timeOfDay;
    const initialMood = targetRef.current.scene.mood;
    const initialSection = getSectionAtmosphere(targetRef.current.section);
    const initialPalette = TIME_PALETTES[initialTod][initialMood];
    const current: Palette & {
      cover: number; sun: number; moon: number; stars: number; rain: number;
      flash: number; flashX: number; flashSeed: number;
      sunX: number; sunY: number; moonX: number; moonY: number;
      cloudX: number; cloudY: number;
    } = {
      skyTop: [...initialPalette.skyTop],
      skyHorizon: [...initialPalette.skyHorizon],
      cloudLit: [...initialPalette.cloudLit],
      cloudShadow: [...initialPalette.cloudShadow],
      rainTint: [...initialPalette.rainTint],
      cover: targetRef.current.scene.cloudCover,
      sun: initialMood === 'clear' ? (initialTod === 'day' ? 1.0 : initialTod === 'twilight' ? 0.55 : 0) : initialTod === 'day' ? 0.16 : 0,
      moon: initialTod === 'night' ? (initialMood === 'clear' ? 1.0 : 0.25) : 0,
      stars: initialTod === 'night' ? (initialMood === 'clear' ? 0.85 : 0.22) : initialMood === 'clear' && initialTod === 'twilight' ? 0.30 : 0,
      rain: targetRef.current.scene.rainIntensity,
      flash: 0,
      flashX: 0.15,
      flashSeed: 1.0,
      sunX: initialSection.sunX,
      sunY: initialSection.sunY,
      moonX: initialSection.moonX,
      moonY: initialSection.moonY,
      cloudX: initialSection.cloudOffsetX,
      cloudY: initialSection.cloudOffsetY,
    };

    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    let rafId = 0;
    let startTime = performance.now();
    let lastTime = startTime;
    let nextFlashAt = startTime + 1400;

    function resize() {
      if (!canvas || !gl) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 1.75);
      const w = Math.max(1, Math.floor(window.innerWidth * dpr));
      const h = Math.max(1, Math.floor(window.innerHeight * dpr));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      gl.viewport(0, 0, canvas.width, canvas.height);
    }

    resize();
    window.addEventListener('resize', resize);

    function renderFrame(now: number) {
      if (!gl || !canvas) return;
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      const elapsed = (now - startTime) / 1000;

      const { scene: targetScene, timeOfDay: tod, section: activeSec } = targetRef.current;
      const palette = TIME_PALETTES[tod][targetScene.mood];
      const secAtmo = getSectionAtmosphere(activeSec);
      const blend = reducedMotion ? 1 : 1 - Math.exp(-dt * 2.8);
      const glide = reducedMotion ? 1 : 1 - Math.exp(-dt * 2.4);

      lerpColor(current.skyTop, palette.skyTop, blend);
      lerpColor(current.skyHorizon, palette.skyHorizon, blend);
      lerpColor(current.cloudLit, palette.cloudLit, blend);
      lerpColor(current.cloudShadow, palette.cloudShadow, blend);
      lerpColor(current.rainTint, palette.rainTint, blend);
      const isClear = targetScene.mood === 'clear';
      const targetSun = isClear ? (tod === 'day' ? 1.0 : tod === 'twilight' ? 0.55 : 0) : (tod === 'day' ? 0.16 : 0);
      const targetMoon = tod === 'night' ? (isClear ? 1.0 : 0.25) : 0;
      const targetStars = tod === 'night' ? (isClear ? 0.85 : 0.22) : (isClear && tod === 'twilight' ? 0.30 : 0);
      current.cover = lerp(current.cover, targetScene.cloudCover, blend);
      current.sun = lerp(current.sun, targetSun, blend);
      current.moon = lerp(current.moon, targetMoon, blend);
      current.stars = lerp(current.stars, targetStars, blend);
      current.rain = lerp(current.rain, targetScene.rainIntensity, blend);
      current.sunX = lerp(current.sunX, secAtmo.sunX, glide);
      current.sunY = lerp(current.sunY, secAtmo.sunY, glide);
      current.moonX = lerp(current.moonX, secAtmo.moonX, glide);
      current.moonY = lerp(current.moonY, secAtmo.moonY, glide);
      current.cloudX = lerp(current.cloudX, secAtmo.cloudOffsetX, glide);
      current.cloudY = lerp(current.cloudY, secAtmo.cloudOffsetY, glide);

      if (!reducedMotion && targetScene.lightning > 0.1) {
        if (now >= nextFlashAt) {
          current.flash = 0.75 + Math.random() * 0.25 * targetScene.lightning;
          current.flashX = (Math.random() * 2 - 1) * 0.55;
          current.flashSeed = Math.random() * 50;
          nextFlashAt = now + 1600 + Math.random() * 2400;
        }
      }
      current.flash = Math.max(0, current.flash - dt * 2.8);

      gl.disable(gl.BLEND);
      gl.useProgram(skyProg);
      gl.bindVertexArray(skyVao);
      gl.uniform2f(skyUniforms.res, canvas.width, canvas.height);
      gl.uniform1f(skyUniforms.time, reducedMotion ? 4.0 : elapsed);
      gl.uniform1f(skyUniforms.cover, current.cover);
      gl.uniform1f(skyUniforms.sun, current.sun);
      gl.uniform1f(skyUniforms.moon, current.moon);
      gl.uniform1f(skyUniforms.stars, current.stars);
      gl.uniform1f(skyUniforms.flash, current.flash);
      gl.uniform1f(skyUniforms.flashX, current.flashX);
      gl.uniform1f(skyUniforms.flashSeed, current.flashSeed);
      gl.uniform2f(skyUniforms.sunPos, current.sunX, current.sunY);
      gl.uniform2f(skyUniforms.moonPos, current.moonX, current.moonY);
      gl.uniform2f(skyUniforms.cloudOffset, current.cloudX, current.cloudY);
      gl.uniform3fv(skyUniforms.skyTop, current.skyTop);
      gl.uniform3fv(skyUniforms.skyHorizon, current.skyHorizon);
      gl.uniform3fv(skyUniforms.cloudLit, current.cloudLit);
      gl.uniform3fv(skyUniforms.cloudShadow, current.cloudShadow);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

      const activeDrops = Math.floor(MAX_DROPS * current.rain);
      if (activeDrops > 0) {
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        gl.useProgram(rainProg);
        gl.bindVertexArray(rainVao);
        gl.uniform1f(rainUniforms.time, reducedMotion ? 1.5 : elapsed);
        gl.uniform1f(rainUniforms.aspect, canvas.width / Math.max(1, canvas.height));
        gl.uniform1f(rainUniforms.intensity, current.rain);
        gl.uniform1f(rainUniforms.wind, 0.35 + current.rain * 0.55);
        gl.uniform3fv(rainUniforms.rainTint, current.rainTint);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, activeDrops);
      }

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(renderFrame);
      }
    }

    redrawRef.current = () => {
      if (reducedMotion) {
        rafId = window.requestAnimationFrame(renderFrame);
      }
    };

    rafId = window.requestAnimationFrame(renderFrame);

    return () => {
      redrawRef.current = null;
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      gl?.deleteBuffer(skyBuf);
      gl?.deleteBuffer(quadBuf);
      gl?.deleteBuffer(dropBuf);
      gl?.deleteVertexArray(skyVao);
      gl?.deleteVertexArray(rainVao);
      gl?.deleteProgram(skyProg);
      gl?.deleteProgram(rainProg);
    };
  }, []);

  return (
    <div className={`weather-canvas-layer weather-${scene.mood} time-${timeOfDay} section-${section}`} aria-hidden="true">
      <canvas ref={canvasRef} className="weather-canvas" />
      {webglFallback && (
        <div className="sky-fallback">
          <div className="sky-stars" />
          <div className="sky-celestial" />
          <div className="sky-cloud sky-cloud-far" />
          <div className="sky-cloud sky-cloud-mid" />
          <div className="sky-cloud sky-cloud-near" />
        </div>
      )}
    </div>
  );
}
