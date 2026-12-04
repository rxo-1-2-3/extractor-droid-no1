/**
 * ジェネレイティブアート背景 — ページごとに異なる幻想的なアニメーション
 * 使い方: <canvas id="genArt" data-art="aurora"></canvas>
 * data-art: aurora | particles | waves | nebula | crystals | constellation | plasma
 */
(function(){
"use strict";

const canvas = document.getElementById("genArt");
if (!canvas) return;
const ctx = canvas.getContext("2d");
const art = canvas.dataset.art || "aurora";

// canvas の配置はここで一元管理する（テンプレート側のインラインstyleに依存しない）
Object.assign(canvas.style, {
  position: "fixed", top: "0", left: "0", width: "100%", height: "100%",
  zIndex: "0", pointerEvents: "none",
  opacity: canvas.dataset.opacity || "0.4",   // 本文が読めるよう控えめに
});

// 本文を背景canvasより前面へ（各テンプレートを個別に直さなくて済むように）
const lift = document.createElement("style");
lift.textContent =
  "body > header, body > nav, body > main, body > footer, body > section," +
  "body > dialog, body > .root, body > .wrap, body > .page-content" +
  "{position:relative;z-index:1}";
document.head.appendChild(lift);

let W, H, dpr;
function resize() {
  dpr = Math.min(window.devicePixelRatio || 1, 2);
  W = window.innerWidth; H = window.innerHeight;
  canvas.width = Math.max(1, Math.round(W * dpr));
  canvas.height = Math.max(1, Math.round(H * dpr));
  canvas.style.width = W + "px"; canvas.style.height = H + "px";
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
resize();
window.addEventListener("resize", () => { resize(); drawFn(); });

let frame = 0;
const palette = (() => {
  const root = getComputedStyle(document.documentElement);
  const a = root.getPropertyValue("--a1").trim() || "#e8c26a";
  return a;
})();

// === AURORA（オーロラ）===
function drawAurora() {
  ctx.fillStyle = "rgba(9,17,29,0.08)";
  ctx.fillRect(0, 0, W, H);
  const t = frame * 0.003;
  for (let i = 0; i < 5; i++) {
    ctx.beginPath();
    const y0 = H * 0.2 + i * H * 0.12;
    ctx.moveTo(0, y0);
    for (let x = 0; x <= W; x += 4) {
      const y = y0 + Math.sin(x * 0.004 + t + i * 1.2) * 40
                    + Math.sin(x * 0.007 - t * 0.6 + i) * 25
                    + Math.cos(x * 0.002 + t * 0.3) * 15;
      ctx.lineTo(x, y);
    }
    ctx.lineTo(W, H); ctx.lineTo(0, H); ctx.closePath();
    const hue = (120 + i * 30 + frame * 0.15) % 360;
    ctx.fillStyle = `hsla(${hue}, 70%, 50%, 0.04)`;
    ctx.fill();
    ctx.strokeStyle = `hsla(${hue}, 80%, 60%, 0.15)`;
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
}

// === PARTICLES（浮遊パーティクル）===
const particles = [];
function initParticles() {
  for (let i = 0; i < 80; i++) {
    particles.push({
      x: Math.random() * W, y: Math.random() * H,
      vx: (Math.random() - 0.5) * 0.5, vy: (Math.random() - 0.5) * 0.5,
      r: Math.random() * 2 + 1, hue: Math.random() * 60 + 180
    });
  }
}
function drawParticles() {
  ctx.fillStyle = "rgba(9,17,29,0.06)";
  ctx.fillRect(0, 0, W, H);
  for (const p of particles) {
    p.x += p.vx; p.y += p.vy;
    if (p.x < 0) p.x = W; if (p.x > W) p.x = 0;
    if (p.y < 0) p.y = H; if (p.y > H) p.y = 0;
    ctx.beginPath();
    ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
    ctx.fillStyle = `hsla(${p.hue + frame * 0.1}, 70%, 65%, 0.6)`;
    ctx.fill();
  }
  // 近いパーティクル同士を線で結ぶ
  for (let i = 0; i < particles.length; i++) {
    for (let j = i + 1; j < particles.length; j++) {
      const dx = particles[i].x - particles[j].x;
      const dy = particles[i].y - particles[j].y;
      const d = Math.sqrt(dx * dx + dy * dy);
      if (d < 120) {
        ctx.beginPath();
        ctx.moveTo(particles[i].x, particles[i].y);
        ctx.lineTo(particles[j].x, particles[j].y);
        ctx.strokeStyle = `hsla(210, 60%, 60%, ${(1 - d / 120) * 0.2})`;
        ctx.lineWidth = 0.5;
        ctx.stroke();
      }
    }
  }
}

// === WAVES（波紋）===
function drawWaves() {
  ctx.fillStyle = "rgba(9,17,29,0.05)";
  ctx.fillRect(0, 0, W, H);
  const t = frame * 0.015;
  const cx = W / 2, cy = H / 2;
  for (let i = 0; i < 8; i++) {
    const r = 50 + i * 60 + Math.sin(t + i) * 20;
    ctx.beginPath();
    for (let a = 0; a < Math.PI * 2; a += 0.02) {
      const rr = r + Math.sin(a * 6 + t + i * 0.5) * 15 + Math.cos(a * 3 - t) * 10;
      const x = cx + Math.cos(a) * rr;
      const y = cy + Math.sin(a) * rr;
      a === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    }
    ctx.closePath();
    const hue = (200 + i * 25 + frame * 0.2) % 360;
    ctx.strokeStyle = `hsla(${hue}, 70%, 55%, 0.2)`;
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
}

// === NEBULA（星雲）===
function drawNebula() {
  ctx.fillStyle = "rgba(9,17,29,0.03)";
  ctx.fillRect(0, 0, W, H);
  const t = frame * 0.005;
  for (let i = 0; i < 3; i++) {
    const cx = W * (0.3 + i * 0.2) + Math.sin(t + i * 2) * 80;
    const cy = H * 0.5 + Math.cos(t * 0.7 + i) * 60;
    const grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, 200 + Math.sin(t + i) * 50);
    const hue = (280 + i * 40 + frame * 0.1) % 360;
    grad.addColorStop(0, `hsla(${hue}, 80%, 50%, 0.06)`);
    grad.addColorStop(0.5, `hsla(${hue + 30}, 60%, 40%, 0.03)`);
    grad.addColorStop(1, "transparent");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);
  }
  // 星
  if (frame % 3 === 0) {
    const sx = Math.random() * W, sy = Math.random() * H;
    ctx.beginPath();
    ctx.arc(sx, sy, Math.random() * 1.5, 0, Math.PI * 2);
    ctx.fillStyle = `hsla(0, 0%, 100%, ${Math.random() * 0.4 + 0.1})`;
    ctx.fill();
  }
}

// === CRYSTALS（結晶成長）===
const crystalPts = [];
function drawCrystals() {
  ctx.fillStyle = "rgba(9,17,29,0.02)";
  ctx.fillRect(0, 0, W, H);
  if (frame % 5 === 0 && crystalPts.length < 300) {
    const a = Math.random() * Math.PI * 2;
    const r = 20 + crystalPts.length * 0.8;
    crystalPts.push({
      x: W/2 + Math.cos(a) * r, y: H/2 + Math.sin(a) * r,
      a, hue: (180 + crystalPts.length * 2) % 360
    });
  }
  for (let i = 1; i < crystalPts.length; i++) {
    const p = crystalPts[i], q = crystalPts[Math.max(0, i - 1 - (i % 6))];
    ctx.beginPath();
    ctx.moveTo(q.x, q.y); ctx.lineTo(p.x, p.y);
    ctx.strokeStyle = `hsla(${p.hue + frame * 0.1}, 60%, 55%, 0.3)`;
    ctx.lineWidth = 1;
    ctx.stroke();
  }
}

// === CONSTELLATION（星座）===
const stars = [];
function initConst() {
  for (let i = 0; i < 120; i++) {
    stars.push({
      x: Math.random() * W, y: Math.random() * H,
      r: Math.random() * 1.8 + 0.3, blink: Math.random() * Math.PI * 2,
      speed: Math.random() * 0.02 + 0.01
    });
  }
}
function drawConstellation() {
  ctx.fillStyle = "rgba(9,17,29,0.06)";
  ctx.fillRect(0, 0, W, H);
  for (const s of stars) {
    const alpha = 0.3 + Math.sin(frame * s.speed + s.blink) * 0.3;
    ctx.beginPath();
    ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
    ctx.fillStyle = `hsla(220, 30%, 85%, ${alpha})`;
    ctx.fill();
  }
  // 近い星をつなぐ
  for (let i = 0; i < stars.length; i++) {
    let nearest = -1, nd = 999;
    for (let j = 0; j < stars.length; j++) {
      if (i === j) continue;
      const d = Math.hypot(stars[i].x - stars[j].x, stars[i].y - stars[j].y);
      if (d < nd && d < 100) { nd = d; nearest = j; }
    }
    if (nearest >= 0) {
      ctx.beginPath();
      ctx.moveTo(stars[i].x, stars[i].y);
      ctx.lineTo(stars[nearest].x, stars[nearest].y);
      ctx.strokeStyle = `hsla(220, 40%, 70%, ${(1 - nd / 100) * 0.12})`;
      ctx.lineWidth = 0.5;
      ctx.stroke();
    }
  }
}

// === PLASMA（プラズマ）===
// 低解像度のオフスクリーンに描いてから全面へ引き伸ばす（putImageDataは拡大できないため）
const plasmaBuf = document.createElement("canvas");
const plasmaCtx = plasmaBuf.getContext("2d");
function drawPlasma() {
  const SCALE = 6;
  const bw = Math.max(2, Math.ceil(W / SCALE)), bh = Math.max(2, Math.ceil(H / SCALE));
  if (plasmaBuf.width !== bw || plasmaBuf.height !== bh) {
    plasmaBuf.width = bw; plasmaBuf.height = bh;
  }
  const t = frame * 0.02;
  const imgData = plasmaCtx.createImageData(bw, bh);
  const d = imgData.data;
  for (let y = 0; y < bh; y++) {
    for (let x = 0; x < bw; x++) {
      const xx = x * SCALE, yy = y * SCALE;
      const v = Math.sin(xx * 0.012 + t) + Math.sin(yy * 0.012 - t * 0.5)
              + Math.sin((xx + yy) * 0.009 + t * 0.3)
              + Math.sin(Math.sqrt(xx * xx + yy * yy) * 0.006);
      const hue = (v * 30 + frame * 0.3 + 200) % 360;
      const c = hslToRgb(((hue % 360) + 360) % 360 / 360, 0.6, 0.18);
      const i = (y * bw + x) * 4;
      d[i] = c[0]; d[i+1] = c[1]; d[i+2] = c[2]; d[i+3] = 70;
    }
  }
  plasmaCtx.putImageData(imgData, 0, 0);
  ctx.clearRect(0, 0, W, H);
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(plasmaBuf, 0, 0, bw, bh, 0, 0, W, H);
}
function hslToRgb(h, s, l) {
  let r, g, b;
  if (s === 0) { r = g = b = l; } else {
    const hue2rgb = (p, q, t) => { if (t < 0) t += 1; if (t > 1) t -= 1; if (t < 1/6) return p + (q-p)*6*t; if (t < 1/2) return q; if (t < 2/3) return p + (q-p)*(2/3-t)*6; return p; };
    const q = l < 0.5 ? l * (1+s) : l + s - l * s, p = 2 * l - q;
    r = hue2rgb(p, q, h + 1/3); g = hue2rgb(p, q, h); b = hue2rgb(p, q, h - 1/3);
  }
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}

// === FLOWFIELD（フローフィールド）===
function drawFlowfield() {
  ctx.fillStyle = "rgba(9,17,29,0.04)";
  ctx.fillRect(0, 0, W, H);
  const t = frame * 0.003;
  const step = 30;
  for (let x = 0; x < W; x += step) {
    for (let y = 0; y < H; y += step) {
      const angle = Math.sin(x * 0.005 + t) * Math.cos(y * 0.005 - t) * Math.PI * 2;
      const len = 12 + Math.sin(x * 0.01 + y * 0.01 + t) * 6;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + Math.cos(angle) * len, y + Math.sin(angle) * len);
      const hue = (angle * 30 + 200 + frame * 0.1) % 360;
      ctx.strokeStyle = `hsla(${hue}, 50%, 55%, 0.15)`;
      ctx.lineWidth = 1;
      ctx.stroke();
    }
  }
}

const DRAWERS = {
  aurora: drawAurora, particles: drawParticles, waves: drawWaves,
  nebula: drawNebula, crystals: drawCrystals, constellation: drawConstellation,
  plasma: drawPlasma, flowfield: drawFlowfield
};

let drawFn = DRAWERS[art] || drawAurora;

function prepare(name) {
  if (name === "particles" && !particles.length) initParticles();
  if (name === "constellation" && !stars.length) initConst();
  if (name === "crystals") crystalPts.length = 0;
}
prepare(art);

/** 外部からアートを切り替える（タブ切替などで使う） */
window.setGenArt = function(name) {
  if (!DRAWERS[name] || drawFn === DRAWERS[name]) return;
  prepare(name);
  drawFn = DRAWERS[name];
  ctx.clearRect(0, 0, W, H);
};

// タブが見えていないときは描画を止める（CPU節約）
let visible = !document.hidden;
document.addEventListener("visibilitychange", () => { visible = !document.hidden; });

// motion を減らす設定のときは静止画1枚だけ描いて終わる
const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");

function loop() {
  if (visible && !reduce.matches) { frame++; drawFn(); }
  requestAnimationFrame(loop);
}
drawFn();
loop();

})();
