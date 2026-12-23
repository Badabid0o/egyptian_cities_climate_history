/* ==========================================================================
   Derived weather scene renderer (HTML5 Canvas, no libraries)
   The source data has tmax, tmin and rain only. Clouds, mist, wind streaks,
   sun/moon positions and heat shimmer are visual approximations that respond
   to the dashboard's derived condition, time-of-day and wind-proxy values.
   ========================================================================== */
(function () {
  "use strict";

  const TAU = Math.PI * 2;

  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function lerp(a, b, t) { return a + (b - a) * t; }
  function smoothstep(a, b, x) {
    const t = clamp((x - a) / (b - a), 0, 1);
    return t * t * (3 - 2 * t);
  }
  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function rgba(c, a) {
    return "rgba(" + Math.round(c[0]) + "," + Math.round(c[1]) + "," + Math.round(c[2]) + "," + clamp(a, 0, 1).toFixed(3) + ")";
  }
  function mixColor(a, b, t) {
    return [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
  }
  function cloneTheme(theme) {
    const out = {};
    for (const k of Object.keys(theme)) out[k] = theme[k].slice();
    return out;
  }

  class WeatherScene {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      this.w = 0; this.h = 0; this.dpr = 1;
      this.time = 0; this.lastTs = null; this.raf = null;
      this.theme = {
        skyTop: [8, 22, 44], skyMid: [21, 62, 88], skyBot: [150, 94, 64],
        glow: [255, 213, 138], accent: [255, 195, 92], thermal: [255, 138, 76]
      };
      this.targetTheme = cloneTheme(this.theme);
      this.target = {
        hour: 16, cloud: 0.08, rain: 0, fog: 0, wind: 0.25,
        windAngle: 0.3, tempNorm: 0.75, clear: 1
      };
      this.cur = Object.assign({}, this.target);
      this.initParticles();
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(canvas);
      this.resize();
      if (!this.reducedMotion) {
        this.loop = this.loop.bind(this);
        this.raf = requestAnimationFrame(this.loop);
      }
      this.draw(0);
    }

    initParticles() {
      const rand = mulberry32(20261211);
      this.stars = Array.from({ length: 82 }, () => ({
        x: rand(), y: rand() * 0.72, r: 0.6 + rand() * 1.35,
        alpha: 0.35 + rand() * 0.55, phase: rand() * TAU, speed: 0.4 + rand() * 1.1
      }));
      this.clouds = Array.from({ length: 8 }, (_, i) => ({
        x: rand() * 1.25, y: 0.15 + rand() * 0.36,
        scale: 0.7 + rand() * 0.8, speed: 0.55 + rand() * 0.75,
        alpha: 0.55 + rand() * 0.4, seed: i * 17.3 + rand() * 4
      }));
      this.rainDrops = Array.from({ length: 72 }, () => ({
        x: rand(), y: rand(), len: 0.7 + rand() * 0.7,
        speed: 0.72 + rand() * 0.65, alpha: 0.45 + rand() * 0.5
      }));
      this.windStreaks = Array.from({ length: 18 }, () => ({
        x: rand(), y: 0.2 + rand() * 0.62,
        len: 0.05 + rand() * 0.13, speed: 0.7 + rand() * 0.8,
        phase: rand() * TAU, alpha: 0.35 + rand() * 0.5
      }));
      this.fogBands = Array.from({ length: 6 }, (_, i) => ({
        x: rand(), y: 0.53 + rand() * 0.3,
        w: 0.45 + rand() * 0.5, h: 0.07 + rand() * 0.08,
        speed: 0.4 + rand() * 0.6, alpha: 0.55 + rand() * 0.4,
        phase: i * 1.7 + rand() * 2
      }));
    }

    setTheme(theme) {
      if (!theme) return;
      const next = cloneTheme(this.theme);
      for (const key of Object.keys(next)) {
        if (Array.isArray(theme[key])) next[key] = theme[key].slice();
      }
      this.targetTheme = next;
      if (this.reducedMotion) {
        this.theme = cloneTheme(next);
        this.draw(0);
      }
    }

    setTarget(target) {
      this.target = Object.assign({}, this.target, target);
      if (this.reducedMotion) {
        this.cur = Object.assign({}, this.target);
        this.theme = cloneTheme(this.targetTheme);
        this.draw(0);
      }
    }

    resize() {
      const rect = this.canvas.getBoundingClientRect();
      if (rect.width < 2 || rect.height < 2) return;
      this.dpr = Math.min(2, window.devicePixelRatio || 1);
      this.w = rect.width;
      this.h = rect.height;
      this.canvas.width = Math.round(rect.width * this.dpr);
      this.canvas.height = Math.round(rect.height * this.dpr);
      if (this.reducedMotion) this.draw(0);
    }

    loop(ts) {
      if (!this.lastTs) this.lastTs = ts;
      const dt = Math.min(0.05, Math.max(0.001, (ts - this.lastTs) / 1000));
      this.lastTs = ts;
      this.time += dt;
      this.draw(dt);
      this.raf = requestAnimationFrame(this.loop);
    }

    relax(dt) {
      if (dt <= 0 || this.reducedMotion) {
        for (const k of Object.keys(this.target)) this.cur[k] = this.target[k];
        this.theme = cloneTheme(this.targetTheme);
        return;
      }
      const alpha = 1 - Math.exp(-dt * 3.0);
      for (const k of Object.keys(this.target)) {
        if (k === "hour") {
          const diff = ((this.target.hour - this.cur.hour + 36) % 24) - 12;
          this.cur.hour = (this.cur.hour + diff * alpha + 24) % 24;
        } else if (k === "windAngle") {
          const diff = ((this.target.windAngle - this.cur.windAngle + Math.PI * 3) % TAU) - Math.PI;
          this.cur.windAngle = this.cur.windAngle + diff * alpha;
        } else {
          this.cur[k] = lerp(this.cur[k], this.target[k], alpha);
        }
      }
      const themeAlpha = 1 - Math.exp(-dt * 2.6);
      for (const key of Object.keys(this.theme)) {
        for (let i = 0; i < 3; i++) {
          this.theme[key][i] = lerp(this.theme[key][i], this.targetTheme[key][i], themeAlpha);
        }
      }
    }

    draw(dt) {
      this.relax(dt);
      if (this.w < 2 || this.h < 2) return;
      const ctx = this.ctx;
      const w = this.w, h = this.h;
      const cur = this.cur;
      const theme = this.theme;
      const hour = cur.hour;
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const night = Math.max(
        1 - smoothstep(4.4, 7.2, hour),
        smoothstep(17.2, 19.6, hour)
      );
      const day = 1 - night;
      const isDay = hour >= 5.4 && hour <= 18.8;
      const horizon = h * 0.78;

      // Sky gradient, tinted slightly by weather.
      const skyTop = mixColor(theme.skyTop, [26, 38, 56], cur.rain * 0.30 + cur.fog * 0.12);
      const skyMid = mixColor(theme.skyMid, [54, 68, 84], cur.rain * 0.32 + cur.fog * 0.22);
      const skyBot = mixColor(theme.skyBot, [86, 96, 104], cur.rain * 0.26 + cur.fog * 0.34);
      const sky = ctx.createLinearGradient(0, 0, 0, h);
      sky.addColorStop(0, rgba(skyTop, 1));
      sky.addColorStop(0.52, rgba(skyMid, 1));
      sky.addColorStop(1, rgba(skyBot, 1));
      ctx.fillStyle = sky;
      ctx.fillRect(0, 0, w, h);

      // Celestial glow and arc position.
      let bodyX, bodyY, bodyProgress;
      if (isDay) {
        bodyProgress = clamp((hour - 5.5) / 13, 0, 1);
      } else {
        const nh = ((hour - 18) % 24 + 24) % 24;
        bodyProgress = clamp(nh / 12, 0, 1);
      }
      bodyX = w * (0.10 + 0.80 * bodyProgress);
      bodyY = horizon - Math.sin(Math.PI * bodyProgress) * h * 0.59;

      const glowColor = isDay ? mixColor(theme.glow, [255, 190, 110], 0.25 * (1 - night)) : [198, 218, 255];
      const glowStrength = isDay ? (1 - cur.rain * 0.55) : (1 - cur.rain * 0.42);
      const halo = ctx.createRadialGradient(bodyX, bodyY, 2, bodyX, bodyY, w * 0.36);
      halo.addColorStop(0, rgba(glowColor, 0.42 * glowStrength));
      halo.addColorStop(0.34, rgba(glowColor, 0.14 * glowStrength));
      halo.addColorStop(1, rgba(glowColor, 0));
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, w, h);

      // Stars (night only, dimmed by cloud and rain).
      const starAlpha = night * (1 - cur.cloud * 0.78) * (1 - cur.fog * 0.5);
      if (starAlpha > 0.03) {
        for (const s of this.stars) {
          const twinkle = 0.72 + 0.28 * Math.sin(this.time * s.speed + s.phase);
          ctx.fillStyle = rgba([255, 247, 232], s.alpha * starAlpha * twinkle);
          ctx.beginPath();
          ctx.arc(s.x * w, s.y * h, s.r, 0, TAU);
          ctx.fill();
        }
      }

      // Sun or moon disc.
      if (isDay) {
        const sunRadius = Math.max(15, Math.min(w, h) * 0.058);
        const sunColor = mixColor([255, 240, 205], theme.accent, 0.45);
        // Rays on clear days.
        const rayAlpha = cur.clear * (1 - cur.cloud * 0.72) * (1 - cur.rain * 0.85) * 0.42;
        if (rayAlpha > 0.02) {
          ctx.save();
          ctx.translate(bodyX, bodyY);
          ctx.rotate(this.time * 0.025);
          ctx.strokeStyle = rgba(sunColor, rayAlpha);
          ctx.lineWidth = 1.7;
          ctx.lineCap = "round";
          const rays = 12;
          for (let i = 0; i < rays; i++) {
            const a = (i / rays) * TAU;
            const inner = sunRadius * 1.55;
            const outer = sunRadius * (2.25 + 0.14 * Math.sin(this.time * 0.7 + i * 1.8));
            ctx.beginPath();
            ctx.moveTo(Math.cos(a) * inner, Math.sin(a) * inner);
            ctx.lineTo(Math.cos(a) * outer, Math.sin(a) * outer);
            ctx.stroke();
          }
          ctx.restore();
        }
        const sunGrad = ctx.createRadialGradient(bodyX - sunRadius * 0.3, bodyY - sunRadius * 0.3, 1, bodyX, bodyY, sunRadius);
        sunGrad.addColorStop(0, "#fffdf2");
        sunGrad.addColorStop(0.55, rgba(sunColor, 1));
        sunGrad.addColorStop(1, rgba(mixColor(sunColor, theme.accent, 0.55), 0.96));
        ctx.fillStyle = sunGrad;
        ctx.beginPath();
        ctx.arc(bodyX, bodyY, sunRadius, 0, TAU);
        ctx.fill();
      } else {
        if (night > 0.12) {
          const moonRadius = Math.max(12, Math.min(w, h) * 0.045);
          const glowMoon = ctx.createRadialGradient(bodyX, bodyY, moonRadius * 0.4, bodyX, bodyY, moonRadius * 3.2);
          glowMoon.addColorStop(0, rgba([210, 226, 255], 0.32 * night));
          glowMoon.addColorStop(1, rgba([210, 226, 255], 0));
          ctx.fillStyle = glowMoon;
          ctx.beginPath();
          ctx.arc(bodyX, bodyY, moonRadius * 3.2, 0, TAU);
          ctx.fill();
          const moonGrad = ctx.createRadialGradient(bodyX - moonRadius * 0.35, bodyY - moonRadius * 0.35, 1, bodyX, bodyY, moonRadius);
          moonGrad.addColorStop(0, "rgba(255,253,241,.98)");
          moonGrad.addColorStop(0.75, "rgba(220,232,250,.94)");
          moonGrad.addColorStop(1, "rgba(170,192,225,.92)");
          ctx.fillStyle = moonGrad;
          ctx.beginPath();
          ctx.arc(bodyX, bodyY, moonRadius, 0, TAU);
          ctx.fill();
          // Soft mare marks.
          ctx.fillStyle = "rgba(132,154,190,.22)";
          ctx.beginPath();
          ctx.arc(bodyX - moonRadius * 0.28, bodyY - moonRadius * 0.2, moonRadius * 0.26, 0, TAU);
          ctx.arc(bodyX + moonRadius * 0.3, bodyY + moonRadius * 0.18, moonRadius * 0.2, 0, TAU);
          ctx.arc(bodyX + moonRadius * 0.06, bodyY + moonRadius * 0.42, moonRadius * 0.14, 0, TAU);
          ctx.fill();
        }
      }

      // Heat shimmer on hot, clear days.
      const heatStrength = clamp((cur.tempNorm - 0.56) / 0.44, 0, 1) * day * cur.clear * (1 - cur.rain);
      if (heatStrength > 0.05) {
        ctx.save();
        ctx.lineWidth = 1.1;
        for (let row = 0; row < 4; row++) {
          const baseY = horizon - 10 + row * 11;
          ctx.strokeStyle = rgba([255, 228, 180], 0.09 * heatStrength);
          ctx.beginPath();
          for (let x = 0; x <= w; x += 14) {
            const y = baseY + Math.sin(x * 0.045 + this.time * 1.6 + row * 1.4) * (2.2 + row * 0.5);
            if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
          }
          ctx.stroke();
        }
        ctx.restore();
      }

      // Layered drifting clouds.
      const cloudAlpha = clamp(cur.cloud, 0, 1);
      if (cloudAlpha > 0.02) {
        const cloudBase = mixColor([245, 241, 230], [72, 89, 112], clamp(night * 0.85 + cur.rain * 0.35, 0, 1));
        for (const c of this.clouds) {
          const speed = (0.007 + cur.wind * 0.028) * c.speed;
          c.x += Math.cos(cur.windAngle) * speed * dt;
          c.y += Math.sin(cur.windAngle) * speed * 0.12 * dt;
          if (c.x > 1.28) { c.x = -0.32; c.y = 0.15 + ((c.seed * 13.7) % 1) * 0.36; }
          if (c.x < -0.4) c.x = 1.25;
          const cx = c.x * w;
          const cy = c.y * h;
          const baseR = Math.min(w, h) * 0.068 * c.scale;
          const alpha = cloudAlpha * c.alpha * 0.68;
          if (alpha < 0.015) continue;
          const puffs = [
            [-baseR * 1.35, baseR * 0.22, baseR * 0.72],
            [-baseR * 0.55, -baseR * 0.18, baseR * 0.98],
            [baseR * 0.28, -baseR * 0.06, baseR * 1.08],
            [baseR * 1.1, baseR * 0.22, baseR * 0.74],
            [0, baseR * 0.38, baseR * 1.25]
          ];
          ctx.fillStyle = rgba(cloudBase, alpha);
          for (const p of puffs) {
            ctx.beginPath();
            ctx.arc(cx + p[0], cy + p[1], p[2], 0, TAU);
            ctx.fill();
          }
        }
      }

      // Wind streaks / current lines.
      const windVisual = clamp(cur.wind, 0, 1);
      if (windVisual > 0.08) {
        ctx.save();
        ctx.lineCap = "round";
        for (const s of this.windStreaks) {
          s.x += (0.15 + windVisual * 0.5) * s.speed * dt * Math.cos(cur.windAngle);
          s.y += (0.15 + windVisual * 0.5) * s.speed * dt * Math.sin(cur.windAngle) * 0.35;
          if (s.x > 1.15) { s.x = -0.15; s.y = 0.2 + ((s.phase * 11.3) % 1) * 0.55; }
          const x1 = s.x * w;
          const y1 = s.y * h;
          const len = s.len * w * (0.7 + windVisual * 0.7);
          const bend = Math.sin(this.time * 1.4 + s.phase) * 5;
          ctx.strokeStyle = rgba([230, 242, 248], windVisual * s.alpha * 0.42);
          ctx.lineWidth = 1.1;
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.quadraticCurveTo(x1 + len * 0.5, y1 + bend, x1 + len, y1 + bend * 0.4);
          ctx.stroke();
        }
        ctx.restore();
      }

      // Desert dune silhouettes.
      const duneTint = mixColor(mixColor([30, 29, 38], [94, 66, 48], day * 0.55), [24, 32, 45], night * 0.5 + cur.rain * 0.25);
      const duneBack = mixColor(duneTint, mixColor(theme.skyBot, [40, 46, 58], 0.45), 0.35);
      const drawDune = (yBase, amp, color, phaseShift) => {
        ctx.fillStyle = rgba(color, 0.68);
        ctx.beginPath();
        ctx.moveTo(0, h);
        ctx.lineTo(0, yBase);
        for (let x = 0; x <= w; x += 20) {
          const y = yBase + Math.sin(x * 0.0075 + phaseShift) * amp + Math.sin(x * 0.018 + phaseShift * 2.1) * amp * 0.36;
          ctx.lineTo(x, y);
        }
        ctx.lineTo(w, h);
        ctx.closePath();
        ctx.fill();
      };
      drawDune(h * 0.865, h * 0.035, duneBack, 0.8);
      drawDune(h * 0.92, h * 0.028, duneTint, 2.6);

      // Fog / mist bands.
      const fogAlpha = clamp(cur.fog, 0, 1);
      if (fogAlpha > 0.02) {
        ctx.save();
        const fogColor = mixColor([232, 228, 214], [118, 133, 150], night * 0.55);
        for (const b of this.fogBands) {
          b.x += (0.006 + cur.wind * 0.018) * b.speed * dt;
          if (b.x > 1.35) b.x = -0.45;
          const cx = b.x * w;
          const cy = b.y * h;
          const rx = b.w * w * 0.5;
          const ry = b.h * h;
          const gradient = ctx.createRadialGradient(cx, cy, 2, cx, cy, rx);
          gradient.addColorStop(0, rgba(fogColor, fogAlpha * b.alpha * 0.34));
          gradient.addColorStop(0.55, rgba(fogColor, fogAlpha * b.alpha * 0.16));
          gradient.addColorStop(1, rgba(fogColor, 0));
          ctx.fillStyle = gradient;
          ctx.save();
          ctx.translate(cx, cy);
          ctx.scale(1, ry / rx);
          ctx.translate(-cx, -cy);
          ctx.beginPath();
          ctx.arc(cx, cy, rx, 0, TAU);
          ctx.fill();
          ctx.restore();
        }
        ctx.restore();
      }

      // Rain streaks and overcast wash.
      const rainAmt = clamp(cur.rain, 0, 1);
      if (rainAmt > 0.015) {
        ctx.save();
        const overcast = ctx.createLinearGradient(0, 0, 0, h);
        overcast.addColorStop(0, rgba([28, 42, 60], 0.20 * rainAmt));
        overcast.addColorStop(1, rgba([18, 28, 42], 0.10 * rainAmt));
        ctx.fillStyle = overcast;
        ctx.fillRect(0, 0, w, h);
        const angle = cur.windAngle;
        const vx = Math.cos(angle);
        const vy = 1;
        const speedBase = h * (0.95 + cur.wind * 0.35);
        ctx.lineCap = "round";
        for (const d of this.rainDrops) {
          const sp = speedBase * d.speed;
          d.x += (vx * sp * 0.42 * dt) / w;
          d.y += (sp * dt) / h;
          if (d.y > 1.12 || d.x > 1.16) {
            d.y = -0.08 - Math.random() * 0.1;
            d.x = Math.random() * 1.25 - 0.12;
          }
          const x = d.x * w;
          const y = d.y * h;
          const len = d.len * (10 + rainAmt * 14);
          ctx.strokeStyle = rgba([188, 224, 255], rainAmt * d.alpha * 0.62);
          ctx.lineWidth = 1 + d.len * 0.5;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x - vx * len * 0.44, y - vy * len);
          ctx.stroke();
        }
        ctx.restore();
      }

      // Atmospheric vignette for legibility and depth.
      const vignette = ctx.createRadialGradient(w * 0.5, h * 0.45, Math.min(w, h) * 0.22, w * 0.5, h * 0.5, Math.max(w, h) * 0.74);
      vignette.addColorStop(0, "rgba(4,8,16,0)");
      vignette.addColorStop(0.72, "rgba(4,8,16,.10)");
      vignette.addColorStop(1, "rgba(4,8,16,.52)");
      ctx.fillStyle = vignette;
      ctx.fillRect(0, 0, w, h);
    }
  }

  window.WeatherScene = WeatherScene;
})();
