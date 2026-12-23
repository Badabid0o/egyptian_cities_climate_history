/* ==========================================================================
   Nile Heat Atlas — interactive dashboard application
   Data comes from window.CLIMATE_DATA (built from the Team 11 pipeline CSVs).
   No network requests, no external dependencies.
   ========================================================================== */
(function () {
  "use strict";

  const DATA = window.CLIMATE_DATA;
  if (!DATA) {
    console.error("CLIMATE_DATA bundle is missing.");
    return;
  }

  const SVG_NS = "http://www.w3.org/2000/svg";
  const TAU = Math.PI * 2;
  const DATES = DATA.dates;
  const N_DAYS = DATES.length;
  const CITIES = DATA.cities;
  const CITY_BY_ID = new Map(CITIES.map((c) => [c.id, c]));
  const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const HOT_THRESHOLD = DATA.meta.counts.hotDayThreshold || 40;

  const elCache = new Map();
  const el = (id) => {
    if (!elCache.has(id)) elCache.set(id, document.getElementById(id));
    return elCache.get(id);
  };
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const round = (v, d = 1) => Math.round(v * Math.pow(10, d)) / Math.pow(10, d);
  const smoothstep = (a, b, x) => {
    const t = clamp((x - a) / (b - a), 0, 1);
    return t * t * (3 - 2 * t);
  };
  const prefersReducedMotion = () =>
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function fmtNum(v, digits = 1) {
    return v == null || Number.isNaN(v) ? "—" : Number(v).toFixed(digits);
  }
  function fmtSigned(v, digits = 2) {
    if (v == null || Number.isNaN(v)) return "—";
    const n = Number(v);
    const sign = n > 0 ? "+" : n < 0 ? "−" : "";
    return sign + Math.abs(n).toFixed(digits);
  }
  function fmtTemp(v, digits = 1, withUnit = true) {
    return v == null || Number.isNaN(v) ? "—" : `${Number(v).toFixed(digits)}${withUnit ? " °C" : "°"}`;
  }
  function fmtRain(v) {
    return v == null || Number.isNaN(v) ? "—" : `${Number(v).toFixed(1)} mm`;
  }
  function normalizeZero(n, digits) {
    return Math.abs(Number(n.toFixed(digits))) < 1e-9 ? 0 : n;
  }
  function parseIso(iso) {
    const [y, m, d] = iso.split("-").map(Number);
    return { y, m: m - 1, d };
  }
  const DATE_PARTS = DATES.map(parseIso);
  function fmtDate(index) {
    const p = DATE_PARTS[index];
    return `${p.d} ${MONTHS_SHORT[p.m]} ${p.y}`;
  }
  function fmtHour(hour, minutes = null) {
    const h = ((Math.floor(hour) % 24) + 24) % 24;
    const mm = minutes == null ? "00" : String(minutes).padStart(2, "0");
    return `${String(h).padStart(2, "0")}:${mm}`;
  }
  function esc(v) {
    return String(v).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  }
  function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  }
  function setIcon(useEl, href) {
    if (useEl) useEl.setAttribute("href", href);
  }

  /* ---------- Color helpers ---------- */
  function hexToRgb(hex) {
    const h = hex.replace("#", "");
    const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h;
    const n = parseInt(full, 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function rgbToHex(rgb) {
    return "#" + rgb.map((c) => clamp(Math.round(c), 0, 255).toString(16).padStart(2, "0")).join("");
  }
  function hexMix(a, b, t) {
    const A = hexToRgb(a), B = hexToRgb(b);
    return rgbToHex([lerp(A[0], B[0], t), lerp(A[1], B[1], t), lerp(A[2], B[2], t)]);
  }
  function rgba(hex, alpha) {
    const c = hexToRgb(hex);
    return `rgba(${c[0]}, ${c[1]}, ${c[2]}, ${round(clamp(alpha, 0, 1), 3)})`;
  }

  /* ---------- City colors for comparison ---------- */
  const CITY_COLORS = {
    aswan: "#ffb454",
    cairo: "#ff8f6b",
    alexandria: "#62d6e8",
    hurghada: "#f4df76",
    "mersa-matruh": "#7fd6a4",
    siwa: "#e3a3ff",
    dakhla: "#f79ac0",
    kharga: "#b8c7ff",
    "el-arish": "#8ee3ef",
    minya: "#ffc58f"
  };

  /* ---------- Derived condition rules (& labels) ---------- */
  const COND_META = {
    clear: {
      chip: "Clear", filter: "Clear / hot", long: "Clear skies", icon: "#i-sun", color: "#ffd166",
      sceneNote: "Dry desert air · heat shimmer is visual only"
    },
    partly: {
      chip: "Partly cloudy", filter: "Partly cloudy", long: "Partly cloudy", icon: "#i-partly", color: "#cfe1f2",
      sceneNote: "Derived from moderate diurnal temperature range"
    },
    rainy: {
      chip: "Rain", filter: "Rainy", long: "Rain", icon: "#i-rain", color: "#9fd2ff",
      sceneNote: "Observed daily rain · intensity is a visual approximation"
    },
    windy: {
      chip: "Windy", filter: "Windy", long: "Blowing wind", icon: "#i-wind", color: "#ffcf8a",
      sceneNote: "Derived wind proxy · direction is a visual drift convention"
    },
    misty: {
      chip: "Mist", filter: "Misty / hazy", long: "Mist / haze", icon: "#i-mist", color: "#d9d6c8",
      sceneNote: "Derived from a narrow diurnal temperature range"
    }
  };

  /* Wind proxy and condition classifier — rule-based derivations, labelled in UI. */
  function windProxy(tmax, tmin, prevTmax) {
    const delta = prevTmax == null || tmax == null ? 0 : tmax - prevTmax;
    const dtr = tmax != null && tmin != null ? tmax - tmin : 0;
    return clamp(2 + 2.2 * Math.abs(delta) + 0.45 * dtr, 0, 60);
  }
  function classifyCondition(rain, wind, dtr) {
    if (rain >= 0.5) return "rainy";
    if (wind >= 16) return "windy";
    if (dtr <= 7.5) return "misty";
    if (dtr <= 12) return "partly";
    return "clear";
  }

  const derivedByCity = new Map();
  const cityStats = new Map();
  function prepareDerived() {
    for (const city of CITIES) {
      const om = city.daily.openMeteo;
      const wind = new Array(N_DAYS);
      const cond = new Array(N_DAYS);
      const delta = new Array(N_DAYS);
      let sumTmax = 0, sumTmin = 0, totalRain = 0, rainCount = 0, hotDays = 0, n = 0;
      for (let i = 0; i < N_DAYS; i++) {
        const tmax = om.tmax[i], tmin = om.tmin[i], rain = om.rain[i];
        const prev = i > 0 ? om.tmax[i - 1] : null;
        const dt = prev == null || tmax == null ? 0 : tmax - prev;
        const dtr = tmax != null && tmin != null ? tmax - tmin : 0;
        const w = windProxy(tmax, tmin, prev);
        wind[i] = w;
        delta[i] = dt;
        cond[i] = classifyCondition(rain == null ? 0 : rain, w, dtr);
        if (tmax != null) sumTmax += tmax;
        if (tmin != null) sumTmin += tmin;
        if (rain != null) { totalRain += rain; rainCount++; }
        if (tmax != null && tmax > HOT_THRESHOLD) hotDays++;
        n++;
      }
      derivedByCity.set(city.id, { wind, cond, delta });
      cityStats.set(city.id, {
        meanTmax: sumTmax / n,
        meanTmin: sumTmin / n,
        totalRain,
        hotDays,
        n,
        rainCount
      });
    }
  }
  function condAt(cityId, index) {
    return derivedByCity.get(cityId).cond[index];
  }
  function windAt(cityId, index) {
    return derivedByCity.get(cityId).wind[index];
  }

  /* Derived hourly temperature: Tmin at 05:00 → Tmax at 15:00 → cool overnight. */
  function hourlyTemp(hour, tmin, tmax) {
    if (tmin == null || tmax == null) return tmax == null ? tmin : tmax;
    const h = ((hour % 24) + 24) % 24;
    if (h >= 5 && h <= 15) return lerp(tmin, tmax, (h - 5) / 10);
    if (h > 15) return lerp(tmax, tmin, (h - 15) / 14);
    return lerp(tmax, tmin, (h + 9) / 14);
  }

  /* ---------- Atmosphere theme engine ---------- */
  const PHASES = {
    night: {
      label: "Night", chip: "Night", icon: "#i-moon", isDay: false,
      palette: {
        skyTop: "#040a16", skyMid: "#0b1b32", skyBot: "#1b2c47", glow: "#7ea7e8", accent: "#a8cbff",
        accent2: "#6fe0d2", mapBg: "#071322", landA: "#122b3f", landB: "#0b1e31",
        thermal: "#6c8fd6", thermalAlpha: 0.17, onAccent: "#081120"
      }
    },
    dawn: {
      label: "Dawn", chip: "Dawn", icon: "#i-sun", isDay: true,
      palette: {
        skyTop: "#15203d", skyMid: "#5a3b54", skyBot: "#d98762", glow: "#ffbf88", accent: "#ffc08a",
        accent2: "#ffab8a", mapBg: "#0a1829", landA: "#1c3147", landB: "#112237",
        thermal: "#ff8f6e", thermalAlpha: 0.22, onAccent: "#1d0f08"
      }
    },
    morning: {
      label: "Morning", chip: "Morning", icon: "#i-sun", isDay: true,
      palette: {
        skyTop: "#0b2747", skyMid: "#1f5c79", skyBot: "#8bc0c9", glow: "#ffe7ae", accent: "#ffd27a",
        accent2: "#7fe3d2", mapBg: "#0a1d30", landA: "#163a50", landB: "#0e2a3d",
        thermal: "#ff9a5c", thermalAlpha: 0.19, onAccent: "#1b1206"
      }
    },
    noon: {
      label: "Solar noon", chip: "Solar noon", icon: "#i-sun", isDay: true,
      palette: {
        skyTop: "#0a2d54", skyMid: "#1e6a8f", skyBot: "#a8d6d6", glow: "#fff1c4", accent: "#ffd76b",
        accent2: "#6fe6d3", mapBg: "#081c2f", landA: "#173f54", landB: "#0f2b3e",
        thermal: "#ff8a4c", thermalAlpha: 0.23, onAccent: "#1c1305"
      }
    },
    golden: {
      label: "Golden hour / Sunset", chip: "Golden hour", icon: "#i-sun", isDay: true,
      palette: {
        skyTop: "#201931", skyMid: "#64384a", skyBot: "#de8d58", glow: "#ffd090", accent: "#ffc46b",
        accent2: "#ff9d76", mapBg: "#0b1728", landA: "#1b3448", landB: "#112436",
        thermal: "#ff8248", thermalAlpha: 0.27, onAccent: "#1d1206"
      }
    }
  };

  function phaseForHour(hour) {
    const h = ((hour % 24) + 24) % 24;
    if (h >= 4.5 && h < 6.5) return "dawn";
    if (h >= 6.5 && h < 10.5) return "morning";
    if (h >= 10.5 && h < 15.5) return "noon";
    if (h >= 15.5 && h < 19) return "golden";
    return "night";
  }

  function computeTheme(hour, temp, condition) {
    const phaseId = phaseForHour(hour);
    const phase = PHASES[phaseId];
    const base = phase.palette;
    const tempNorm = clamp((temp - 8) / 38, 0, 1);
    const hot = smoothstep(0.60, 0.92, tempNorm);
    const cool = smoothstep(0.38, 0.08, tempNorm);
    const rainW = condition === "rainy" ? 0.58 : 0;
    const cloudW = condition === "partly" ? 0.26 : condition === "misty" ? 0.18 : condition === "windy" ? 0.13 : 0;
    const fogW = condition === "misty" ? 0.34 : 0;
    const gray = clamp(rainW + cloudW * 0.8 + fogW * 0.8, 0, 0.7);

    let { skyTop, skyMid, skyBot, glow, accent, accent2, mapBg, landA, landB, thermal, thermalAlpha, onAccent } = base;
    if (hot > 0) {
      accent = hexMix(accent, "#ff9a5c", 0.36 * hot);
      glow = hexMix(glow, "#ffb26b", 0.30 * hot);
      skyBot = hexMix(skyBot, phase.isDay ? "#b5603f" : "#3a2a3f", 0.22 * hot * (phase.isDay ? 1 : 0.5));
      skyMid = hexMix(skyMid, phase.isDay ? "#7a4338" : "#1c2038", 0.15 * hot * (phase.isDay ? 1 : 0.4));
      thermal = hexMix(thermal, "#ff7f45", 0.5 * hot);
      thermalAlpha += 0.06 * hot;
    }
    if (cool > 0) {
      accent = hexMix(accent, "#96d0ff", 0.34 * cool);
      glow = hexMix(glow, "#b5d4ff", 0.28 * cool);
      thermal = hexMix(thermal, "#5b9bd5", 0.45 * cool);
    }
    if (gray > 0) {
      skyTop = hexMix(skyTop, "#36465a", gray * 0.8);
      skyMid = hexMix(skyMid, "#5c6d7d", gray * 0.72);
      skyBot = hexMix(skyBot, "#98a3ab", gray * 0.6);
      glow = hexMix(glow, "#dfe6ea", gray * 0.72);
      accent = hexMix(accent, "#dfe6ea", gray * 0.25);
      thermal = hexMix(thermal, "#8193a3", gray * 0.55);
      landA = hexMix(landA, "#25384a", gray * 0.35);
      landB = hexMix(landB, "#162636", gray * 0.35);
    }

    const panelA = rgba(hexMix(mapBg, "#030812", 0.28), 0.88);
    const panelB = rgba(hexMix(skyMid, mapBg, 0.55), 0.72);
    const theme = {
      phaseId, phaseLabel: phase.label, phaseChip: phase.chip, phaseIcon: phase.icon, isDay: phase.isDay,
      skyTop, skyMid, skyBot, glow, accent, accent2, mapBg, landA, landB, thermal, thermalAlpha, onAccent, panelA, panelB,
      tempNorm, hot, cool, gray, temp
    };
    return theme;
  }

  function themeToScene(theme) {
    return {
      skyTop: hexToRgb(theme.skyTop),
      skyMid: hexToRgb(theme.skyMid),
      skyBot: hexToRgb(theme.skyBot),
      glow: hexToRgb(theme.glow),
      accent: hexToRgb(theme.accent),
      thermal: hexToRgb(theme.thermal)
    };
  }

  function applyTheme(theme) {
    const s = document.documentElement.style;
    s.setProperty("--sky-top", theme.skyTop);
    s.setProperty("--sky-mid", theme.skyMid);
    s.setProperty("--sky-bot", theme.skyBot);
    s.setProperty("--glow", theme.glow);
    s.setProperty("--accent", theme.accent);
    s.setProperty("--accent-2", theme.accent2);
    s.setProperty("--panel-a", theme.panelA);
    s.setProperty("--panel-b", theme.panelB);
    s.setProperty("--panel-soft", "rgba(255, 255, 255, 0.055)");
    s.setProperty("--map-bg", theme.mapBg);
    s.setProperty("--land-a", theme.landA);
    s.setProperty("--land-b", theme.landB);
    s.setProperty("--thermal", rgba(theme.thermal, theme.thermalAlpha));
    s.setProperty("--map-glow", theme.glow);
    s.setProperty("--on-accent", theme.onAccent);
  }

  /* ---------- Application state ---------- */
  const DEFAULT_DATE_INDEX = Math.max(0, DATES.indexOf("2008-07-15"));
  const state = {
    cityId: "aswan",
    dateIndex: DEFAULT_DATE_INDEX,
    hour: 16,
    timeMode: "manual",
    timePlaying: false,
    layer: "temp",
    filter: "all",
    explorerSource: "Open-Meteo",
    explorerMetric: "tmax",
    compareCities: ["aswan", "cairo", "alexandria"],
    datePlaying: false,
    dateTimer: null,
    timeTimer: null,
    liveTimer: null,
    spotlightMonth: null,
    focusCityId: null,
    zoom: { k: 1, tx: 0, ty: 0 },
    zoomAnim: null,
    drawerOpen: false,
    lastTopChip: ""
  };
  let scene = null;
  let lastTheme = null;

  function getCity(id) {
    return CITY_BY_ID.get(id || state.cityId);
  }
  function effectiveHour() {
    if (state.timeMode === "live") {
      const now = new Date();
      return now.getHours() + now.getMinutes() / 60 + now.getSeconds() / 3600;
    }
    return state.hour;
  }

  /* ---------- Atmosphere console + time-of-day controls ---------- */
  function updateArc(hour) {
    const orb = el("arcOrb");
    if (!orb) return;
    let p, isDay;
    const h = ((hour % 24) + 24) % 24;
    if (h >= 5.5 && h <= 18.5) {
      isDay = true;
      p = clamp((h - 5.5) / 13, 0, 1);
      const x = 115 - 95 * Math.cos(Math.PI * p);
      const y = 106 - 95 * Math.sin(Math.PI * p);
      orb.setAttribute("transform", `translate(${(x - 115).toFixed(2)} ${(y - 11).toFixed(2)})`);
    } else {
      isDay = false;
      const elapsed = h > 18.5 ? h - 18.5 : h + 5.5;
      p = clamp(elapsed / 11, 0, 1);
      const x = 115 + 95 * Math.cos(Math.PI * p);
      const y = 106 - 95 * Math.sin(Math.PI * p);
      orb.setAttribute("transform", `translate(${(x - 115).toFixed(2)} ${(y - 11).toFixed(2)})`);
    }
    const dot = el("arcOrbDot");
    if (dot) dot.style.fill = isDay ? "var(--accent)" : "var(--accent-2)";
    const glow = el("arcOrbGlow");
    if (glow) glow.style.color = isDay ? "var(--accent)" : "var(--accent-2)";
  }

  function updateAtmosphere() {
    const city = getCity(state.cityId);
    const i = state.dateIndex;
    const om = city.daily.openMeteo;
    const tmax = om.tmax[i], tmin = om.tmin[i], rain = om.rain[i];
    const hour = effectiveHour();
    const temp = hourlyTemp(hour, tmin, tmax);
    const cond = condAt(city.id, i);
    const meta = COND_META[cond];
    const theme = computeTheme(hour, temp, cond);
    lastTheme = theme;
    applyTheme(theme);
    if (scene) {
      scene.setTheme(themeToScene(theme));
      updateScene();
    }

    const chipText = `${theme.phaseChip} · ${meta.chip}`;
    if (chipText !== state.lastTopChip) {
      state.lastTopChip = chipText;
      el("topThemeChip").textContent = chipText;
    }
    el("atmosCity").textContent = city.name;
    el("atmosDate").textContent = fmtDate(i);
    el("phaseLabel").textContent = theme.phaseLabel;
    setIcon(el("phaseIconUse"), theme.phaseIcon);
    el("hourTemp").textContent = fmtNum(temp, 1);
    el("atmosTmax").textContent = fmtTemp(tmax, 1, false);
    el("atmosTmin").textContent = fmtTemp(tmin, 1, false);
    el("atmosRain").textContent = fmtRain(rain);
    el("atmosCondition").textContent = meta.long;
    setIcon(el("atmosConditionIcon"), meta.icon);

    updateArc(hour);

    const displayHour = state.timeMode === "live" ? Math.floor(hour) % 24 : state.hour;
    el("timeSlider").value = displayHour;
    el("timeSlider").style.setProperty("--fill", `${(displayHour / 23) * 100}%`);
    if (state.timeMode === "live") {
      const now = new Date();
      el("timeReadout").textContent = fmtHour(hour, now.getMinutes());
      el("timeModeNote").textContent = "Live local clock · hourly view";
    } else {
      el("timeReadout").textContent = fmtHour(state.hour, null);
      el("timeModeNote").textContent = state.timePlaying ? "Playing through the day · manual preview" : "Manual preview · scrub or play";
    }
    el("timeLiveBtn").setAttribute("aria-pressed", String(state.timeMode === "live"));
    el("timeManualBtn").setAttribute("aria-pressed", String(state.timeMode === "manual"));
    setIcon(el("timePlayIcon"), state.timePlaying ? "#i-pause" : "#i-play");
    const playBtn = el("timePlayBtn");
    playBtn.setAttribute("aria-label", state.timePlaying ? "Pause time-of-day animation" : "Play time-of-day animation");
    playBtn.setAttribute("title", state.timePlaying ? "Pause time-of-day animation" : "Play time-of-day animation");
  }

  function stopTimePlay() {
    if (state.timeTimer) { clearInterval(state.timeTimer); state.timeTimer = null; }
    state.timePlaying = false;
  }
  function startTimePlay() {
    if (state.timePlaying) return;
    if (state.timeMode === "live") {
      state.hour = Math.floor(effectiveHour()) % 24;
      stopLiveClock();
      state.timeMode = "manual";
    }
    state.timePlaying = true;
    state.timeTimer = setInterval(() => {
      state.hour = (state.hour + 1) % 24;
      updateAtmosphere();
    }, 520);
    updateAtmosphere();
  }
  function stopLiveClock() {
    if (state.liveTimer) { clearInterval(state.liveTimer); state.liveTimer = null; }
  }
  function setTimeMode(mode) {
    if (mode === state.timeMode) return;
    if (mode === "live") {
      stopTimePlay();
      state.timeMode = "live";
      stopLiveClock();
      state.liveTimer = setInterval(() => { if (state.timeMode === "live") updateAtmosphere(); }, 15000);
    } else {
      if (state.timeMode === "live") state.hour = Math.floor(effectiveHour()) % 24;
      state.timeMode = "manual";
      stopLiveClock();
    }
    updateAtmosphere();
  }

  function bindTimeControls() {
    el("timeSlider").addEventListener("input", (e) => {
      if (state.timePlaying) stopTimePlay();
      if (state.timeMode === "live") {
        state.timeMode = "manual";
        stopLiveClock();
      }
      state.hour = clamp(Number(e.target.value), 0, 23);
      updateAtmosphere();
    });
    el("timePlayBtn").addEventListener("click", () => {
      if (state.timePlaying) { stopTimePlay(); updateAtmosphere(); }
      else startTimePlay();
    });
    el("timeLiveBtn").addEventListener("click", () => setTimeMode("live"));
    el("timeManualBtn").addEventListener("click", () => setTimeMode("manual"));
  }

  /* ---------- Projection & map geometry ---------- */
  const MAP = { W: 1000, H: 930, x0: 52, x1: 952, y0: 42, y1: 898, lonMin: 24.4, lonMax: 37.2, latMin: 21.6, latMax: 31.9 };
  const projX = (lon) => MAP.x0 + ((lon - MAP.lonMin) / (MAP.lonMax - MAP.lonMin)) * (MAP.x1 - MAP.x0);
  const projY = (lat) => MAP.y0 + ((MAP.latMax - lat) / (MAP.latMax - MAP.latMin)) * (MAP.y1 - MAP.y0);
  const project = ([lon, lat]) => [round(projX(lon), 1), round(projY(lat), 1)];
  const CITY_POS = new Map(CITIES.map((c) => [c.id, { x: projX(c.lon), y: projY(c.lat) }]));

  const EGYPT_OUTLINE = [
    [25.13, 31.62], [26.3, 31.48], [27.25, 31.35], [28.4, 31.17], [29.35, 31.05], [29.92, 31.19],
    [30.42, 31.46], [30.95, 31.56], [31.45, 31.62], [31.95, 31.52], [32.32, 31.26], [32.9, 31.14],
    [33.82, 31.12], [34.22, 31.29], [34.42, 31.05], [34.62, 30.35], [34.94, 29.52], [34.62, 28.85],
    [34.38, 28.1], [34.25, 27.72], [33.98, 27.8], [33.72, 28.2], [33.48, 28.6], [33.05, 29.25],
    [32.62, 29.72], [32.53, 29.96], [32.28, 29.72], [32.45, 29.35], [32.8, 28.85], [33.15, 28.32],
    [33.82, 27.23], [33.98, 26.72], [34.3, 26.08], [34.9, 25.05], [35.45, 24.25], [35.85, 23.95],
    [36.25, 22.9], [36.85, 22.0], [34.0, 22.0], [32.0, 22.0], [30.0, 22.0], [28.0, 22.0],
    [25.0, 22.0], [25.0, 24.0], [25.0, 26.0], [25.0, 28.0], [25.0, 29.7], [25.02, 30.6]
  ];
  const NILE_MAIN = [
    [32.88, 23.96], [32.66, 24.35], [32.54, 24.65], [32.62, 25.05], [32.64, 25.3], [32.64, 25.7],
    [32.7, 26.15], [32.38, 26.3], [32.05, 26.42], [31.7, 26.56], [31.35, 26.9], [31.18, 27.18],
    [30.98, 27.6], [30.75, 28.08], [30.88, 28.55], [31.1, 29.07], [31.22, 29.55], [31.23, 29.95],
    [31.22, 30.05]
  ];
  const NILE_ROSETTA = [[31.22, 30.05], [30.95, 30.45], [30.72, 30.85], [30.55, 31.15], [30.4, 31.46]];
  const NILE_DAMIETTA = [[31.22, 30.05], [31.4, 30.4], [31.58, 30.85], [31.72, 31.18], [31.82, 31.52]];
  const LAKE_NASSER = [
    [31.22, 22.3], [31.55, 22.42], [31.82, 22.78], [31.78, 23.08], [32.12, 23.24], [32.08, 23.56],
    [32.5, 23.7], [32.78, 23.95], [32.52, 24.06], [32.16, 23.86], [31.9, 23.6], [31.55, 23.36],
    [31.35, 22.96], [31.2, 22.62]
  ];

  function polyPath(points, closed = true) {
    return points.map(([lon, lat], idx) => {
      const [x, y] = project([lon, lat]);
      return `${idx === 0 ? "M" : "L"}${x} ${y}`;
    }).join(" ") + (closed ? " Z" : "");
  }
  function smoothPath(points, closed = false) {
    const pts = points.map(project);
    const n = pts.length;
    if (n < 3) return polyPath(points, closed);
    const at = (i) => {
      if (closed) return pts[(i + n) % n];
      return pts[clamp(i, 0, n - 1)];
    };
    let d = `M${pts[0][0]} ${pts[0][1]}`;
    const segs = closed ? n : n - 1;
    for (let i = 0; i < segs; i++) {
      const p0 = at(i - 1), p1 = at(i), p2 = at(i + 1), p3 = at(i + 2);
      const c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      const c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += ` C${c1x.toFixed(1)} ${c1y.toFixed(1)} ${c2x.toFixed(1)} ${c2y.toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
    }
    return d + (closed ? " Z" : "");
  }

  /* ---------- Map layers ---------- */
  const LAYERS = {
    temp: {
      title: "Daily Tmax", derived: "observed", unit: "°C", domain: [10, 47],
      stops: ["#3f7fae", "#5eb6b4", "#f0c85a", "#f09a4a", "#e0533c"],
      legendMin: "10°", legendMax: "47°", decimals: 1, suffix: "°C",
      badge: (v) => `${fmtNum(v, 1)}°`,
      value: (city, i) => city.daily.openMeteo.tmax[i]
    },
    anomaly: {
      title: "Tmax anomaly vs normals", derived: "derived", unit: "°C", domain: [-4.5, 3],
      stops: ["#4a7fb8", "#7fb4d4", "#d9d2bd", "#f3b54a", "#e5583e"],
      legendMin: "−4.5°", legendMax: "+3.0°", decimals: 2, suffix: "°C",
      badge: (v) => `${fmtSigned(v, 1)}°`,
      value: (city, i) => city.monthly.openMeteo.tmaxDiff[DATE_PARTS[i].m]
    },
    rain: {
      title: "Daily rain", derived: "observed", unit: "mm", domain: [0, 25],
      stops: ["#24425e", "#337b9e", "#45aecb", "#6fd9ea", "#c1f5ff"],
      legendMin: "0 mm", legendMax: "25+ mm", decimals: 1, suffix: " mm",
      badge: (v) => `${fmtNum(v, 1)} mm`,
      value: (city, i) => city.daily.openMeteo.rain[i]
    },
    wind: {
      title: "Derived wind proxy", derived: "derived", unit: "km/h", domain: [0, 42],
      stops: ["#2f6d7d", "#4fa6a0", "#d3cb66", "#ef9a52", "#de4d3d"],
      legendMin: "0", legendMax: "42+ km/h", decimals: 1, suffix: " km/h",
      badge: (v) => `${fmtNum(v, 0)}`,
      value: (city, i) => windAt(city.id, i)
    }
  };

  function scaleColor(stops, domain, value) {
    const [d0, d1] = domain;
    const t = clamp((value - d0) / (d1 - d0), 0, 1);
    const seg = Math.min(stops.length - 1, Math.floor(t * (stops.length - 1)));
    const local = t * (stops.length - 1) - seg;
    const next = Math.min(stops.length - 1, seg + 1);
    return hexMix(stops[seg], stops[next], local);
  }
  function formatLayerValue(layerId, v) {
    const def = LAYERS[layerId];
    if (v == null) return "—";
    if (layerId === "anomaly") return `${fmtSigned(v, 2)} °C`;
    if (layerId === "rain") return `${fmtNum(v, 1)} mm`;
    if (layerId === "wind") return `${fmtNum(v, 1)} km/h`;
    return `${fmtNum(v, 1)} °C`;
  }

  const heatRefs = new Map();
  const markerRefs = new Map();
  let svgScaleCache = 0.34;
  let mapBuilt = false;

  function measureMapScale() {
    const svg = el("egyptMap");
    const ctm = svg.getScreenCTM ? svg.getScreenCTM() : null;
    svgScaleCache = ctm && ctm.a ? ctm.a : (svg.clientWidth || 684) / MAP.W;
    updateMarkerScales();
  }

  function buildMapBase() {
    if (mapBuilt) return;
    mapBuilt = true;
    const svg = el("egyptMap");
    const world = el("mapWorld");
    const landD = polyPath(EGYPT_OUTLINE, true);
    el("egyptLand").setAttribute("d", landD);

    // Clip the interpolated heat field to Egypt's outline.
    const defs = $("defs", svg);
    const clip = svgEl("clipPath", { id: "landClip" });
    clip.appendChild(svgEl("path", { d: landD }));
    defs.appendChild(clip);
    el("heatLayer").setAttribute("clip-path", "url(#landClip)");

    // Nile, delta branches and Lake Nasser.
    const nile = el("nileGroup");
    nile.innerHTML = "";
    nile.appendChild(svgEl("path", { d: smoothPath(LAKE_NASSER, true), class: "lake" }));
    nile.appendChild(svgEl("path", { d: smoothPath(NILE_MAIN, false) }));
    nile.appendChild(svgEl("path", { d: smoothPath(NILE_ROSETTA, false) }));
    nile.appendChild(svgEl("path", { d: smoothPath(NILE_DAMIETTA, false) }));

    // Graticule moves with the map.
    const grid = el("mapGrid");
    grid.innerHTML = "";
    world.insertBefore(grid, world.firstChild);
    for (let lon = 26; lon <= 38; lon += 2) {
      const x = round(projX(lon), 1);
      const line = svgEl("line", { x1: x, y1: 0, x2: x, y2: MAP.H });
      grid.appendChild(line);
    }
    for (let lat = 22; lat <= 32; lat += 2) {
      const y = round(projY(lat), 1);
      const line = svgEl("line", { x1: 0, y1: y, x2: MAP.W, y2: y });
      grid.appendChild(line);
    }

    // Heat circles are reused between renders so colours can ease.
    const heat = el("heatLayer");
    heat.innerHTML = "";
    for (const city of CITIES) {
      const pos = CITY_POS.get(city.id);
      const outer = svgEl("circle", { cx: round(pos.x, 1), cy: round(pos.y, 1), r: 310, opacity: 0.22 });
      const inner = svgEl("circle", { cx: round(pos.x, 1), cy: round(pos.y, 1), r: 115, opacity: 0.46 });
      heat.appendChild(outer);
      heat.appendChild(inner);
      heatRefs.set(city.id, { outer, inner });
    }

    // Markers: icon badge above, name pill below, core dot on the city.
    const layer = el("cityLayer");
    layer.innerHTML = "";
    for (const city of CITIES) {
      const pos = CITY_POS.get(city.id);
      const g = svgEl("g", { class: "city-marker", tabindex: "0", role: "button", transform: `translate(${pos.x.toFixed(1)} ${pos.y.toFixed(1)})` });
      const inner = svgEl("g", { class: "marker-inner" });
      const halo = svgEl("circle", { class: "marker-halo", r: 18 });
      const ring = svgEl("circle", { class: "marker-ring", r: 25 });
      const labelBg = svgEl("rect", { class: "marker-label-bg", x: -40, y: 27, width: 80, height: 24, rx: 12 });
      const labelText = svgEl("text", { class: "marker-label-text", x: 0, y: 43.4, "text-anchor": "middle" });
      labelText.textContent = city.name;
      const core = svgEl("circle", { class: "marker-core", r: 5.5 });
      const icon = svgEl("use", { class: "marker-icon", href: COND_META.clear.icon, x: -8, y: -42, width: 16, height: 16 });
      [halo, ring, labelBg, labelText, core, icon].forEach((n) => inner.appendChild(n));
      g.appendChild(inner);
      layer.appendChild(g);
      markerRefs.set(city.id, { g, inner, halo, ring, labelBg, labelText, core, icon });

      g.addEventListener("pointerenter", () => showCityTooltip(city.id));
      g.addEventListener("pointerleave", hideCityTooltip);
      g.addEventListener("focus", () => showCityTooltip(city.id));
      g.addEventListener("blur", hideCityTooltip);
      g.addEventListener("click", (e) => { e.stopPropagation(); selectCity(city.id, { zoom: true }); });
      g.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectCity(city.id, { zoom: true }); }
      });
    }

    applyZoomTransform();
  }

  function cityCondition(cityId, i) {
    return COND_META[condAt(cityId, i)];
  }

  function buildCityTooltip(city, i) {
    const om = city.daily.openMeteo;
    const tmax = om.tmax[i], tmin = om.tmin[i], rain = om.rain[i];
    const cond = cityCondition(city.id, i);
    const w = windAt(city.id, i);
    const month = DATE_PARTS[i].m;
    const anom = city.monthly.openMeteo.tmaxDiff[month];
    const noaaT = city.daily.noaa.tmax[i];
    const period = city.monthly.wiki.period[month] || "period not stated";
    const rows = [
      ["Tmax · Open-Meteo", fmtTemp(tmax)],
      ["Tmin · Open-Meteo", fmtTemp(tmin)],
      ["Daily rain", fmtRain(rain)]
    ];
    if (noaaT != null) rows.push(["NOAA Tmax", fmtTemp(noaaT)]);
    rows.push(["Wind proxy (derived)", `${fmtNum(w, 1)} km/h`]);
    rows.push([`${MONTHS_SHORT[month]} Tmax anomaly`, `${fmtSigned(anom, 2)} °C`]);
    const sub = `${fmtDate(i)} · ${cond.filter} · ${city.elevation != null ? `${fmtNum(city.elevation, 0)} m elev.` : "elev. not listed"}`;
    return `<h4>${esc(city.name)}</h4><div class="tt-sub">${esc(sub)}</div>` +
      `<div class="tt-grid">${rows.map(([k, v]) => `<span>${esc(k)}</span><b>${esc(v)}</b>`).join("")}</div>` +
      `<div class="tt-derived">Condition is derived · anomaly vs ${esc(period)} normal · click to zoom into the scene</div>`;
  }

  function showCityTooltip(cityId) {
    const city = CITY_BY_ID.get(cityId);
    const ref = markerRefs.get(cityId);
    if (!city || !ref || ref.g.classList.contains("dimmed") || state.zoomAnim) return;
    const tip = el("mapTooltip");
    tip.innerHTML = buildCityTooltip(city, state.dateIndex);
    tip.hidden = false;
    const pos = CITY_POS.get(cityId);
    const z = state.zoom;
    const svg = el("egyptMap");
    const ctm = svg.getScreenCTM();
    if (!ctm) { tip.hidden = true; return; }
    const pt = svg.createSVGPoint();
    pt.x = pos.x * z.k + z.tx;
    pt.y = pos.y * z.k + z.ty;
    const sp = pt.matrixTransform(ctm);
    positionTipAt(el("mapStage"), tip, sp.x, sp.y, 20, 12);
  }
  function hideCityTooltip() {
    const tip = el("mapTooltip");
    if (tip) tip.hidden = true;
  }
  function positionTipAt(container, tip, clientX, clientY, dx, dy) {
    const rect = container.getBoundingClientRect();
    tip.hidden = false;
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let left = clientX - rect.left + dx;
    if (left + tw > rect.width - 8) left = clientX - rect.left - tw - dx;
    left = clamp(left, 8, Math.max(8, rect.width - tw - 8));
    let top = clientY - rect.top + dy;
    if (top + th > rect.height - 8) top = clientY - rect.top - th - dy;
    top = clamp(top, 8, Math.max(8, rect.height - th - 8));
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }

  function visibleCities(i) {
    return CITIES.filter((c) => state.filter === "all" || condAt(c.id, i) === state.filter);
  }

  function renderHeatLayer(i) {
    const def = LAYERS[state.layer];
    for (const city of CITIES) {
      const refs = heatRefs.get(city.id);
      if (!refs) continue;
      const visible = state.filter === "all" || condAt(city.id, i) === state.filter;
      const v = def.value(city, i);
      if (!visible || v == null) {
        refs.outer.setAttribute("display", "none");
        refs.inner.setAttribute("display", "none");
        continue;
      }
      const color = scaleColor(def.stops, def.domain, v);
      refs.outer.removeAttribute("display");
      refs.inner.removeAttribute("display");
      refs.outer.setAttribute("fill", color);
      refs.inner.setAttribute("fill", color);
    }
  }

  function updateMarkerScales() {
    if (!markerRefs.size) return;
    // On narrow map stages the ten pins crowd together at overview zoom. Shrink labels
    // there, then ease back to full size once the user zooms into a city.
    const stageW = (el("mapStage") && el("mapStage").clientWidth) || 1000;
    const phoneFactor = clamp(0.62 + ((stageW - 280) / 300) * 0.38, 0.62, 1);
    const zoomRelief = smoothstep(1.25, 2.4, state.zoom.k);
    const factor = lerp(phoneFactor, 1, zoomRelief);
    const s = factor / (svgScaleCache * state.zoom.k);
    for (const ref of markerRefs.values()) ref.inner.setAttribute("transform", `scale(${s.toFixed(4)})`);
  }

  // On compact maps the Dakhla/Kharga labels sit side by side under adjacent dots;
  // nudge them apart gently so both stay readable. Values are label-width fractions.
  const COMPACT_LABEL_NUDGE = { dakhla: -0.44, kharga: 0.26, "mersa-matruh": -0.22, alexandria: 0.22 };

  function renderMarkers(i) {
    const def = LAYERS[state.layer];
    const layerEl = el("cityLayer");
    const stageW = (el("mapStage") && el("mapStage").clientWidth) || 1000;
    const compact = stageW < 560 && state.zoom.k < 1.7;
    for (const city of CITIES) {
      const ref = markerRefs.get(city.id);
      if (!ref) continue;
      const cond = condAt(city.id, i);
      const meta = COND_META[cond];
      const visible = state.filter === "all" || cond === state.filter;
      const selected = city.id === state.cityId;
      ref.g.classList.toggle("selected", selected);
      ref.g.classList.toggle("dimmed", !visible);
      ref.g.setAttribute("tabindex", visible ? "0" : "-1");
      ref.g.setAttribute("aria-hidden", visible ? "false" : "true");
      const label = `${city.name}${selected ? " (selected)" : ""}: ${fmtTemp(city.daily.openMeteo.tmax[i])} daily Tmax, derived condition ${meta.filter}. Activate to zoom into the scene.`;
      ref.g.setAttribute("aria-label", label);
      setIcon(ref.icon, meta.icon);
      ref.icon.style.color = meta.color;

      const v = def.value(city, i);
      const showValue = selected && v != null && el("mapStage").clientWidth >= 620;
      const text = showValue ? `${city.name} · ${def.badge(v)}` : city.name;
      if (ref.labelText.textContent !== text) ref.labelText.textContent = text;
      const width = Math.max(48, text.length * 8.9 + 20);
      const dx = compact ? (COMPACT_LABEL_NUDGE[city.id] || 0) * width : 0;
      ref.labelBg.setAttribute("x", (dx - width / 2).toFixed(1));
      ref.labelBg.setAttribute("width", width.toFixed(1));
      ref.labelText.setAttribute("x", dx.toFixed(1));
      if (selected) layerEl.appendChild(ref.g);
    }
    updateMarkerScales();
  }

  function updateLegend() {
    const def = LAYERS[state.layer];
    el("legendTitle").textContent = def.title;
    el("legendDerived").textContent = def.derived;
    el("legendBar").style.background = `linear-gradient(90deg, ${def.stops.join(", ")})`;
    el("legendMin").textContent = def.legendMin;
    el("legendMax").textContent = def.legendMax;
  }

  function updateMapCaption(i) {
    const dateLabel = fmtDate(i);
    const monthName = MONTHS_LONG[DATE_PARTS[i].m];
    const captions = {
      temp: `Observed Open-Meteo daily Tmax for ${dateLabel}. City icons mark the derived daily condition; blurred glows are interpolated between city points for continuity.`,
      anomaly: `Monthly Tmax anomaly against Wikipedia normals for ${monthName}: observed 2005–2008 monthly mean minus the normal. Positive means warmer than the reference; normal periods vary by city.`,
      rain: `Observed Open-Meteo daily rain for ${dateLabel}. NOAA rain is far too incomplete to map reliably; glows are interpolated between city points.`,
      wind: `Derived wind proxy for ${dateLabel}: 2 + 2.2 × |day-to-day ΔTmax| + 0.45 × diurnal range (km/h, capped 0–60). This is a visual proxy, not measured wind.`
    };
    el("mapCaption").textContent = captions[state.layer];
  }

  function renderMap() {
    if (!mapBuilt) return;
    const i = state.dateIndex;
    el("mapDateLabel").textContent = fmtDate(i);
    renderHeatLayer(i);
    renderMarkers(i);
    updateLegend();
    updateMapCaption(i);
    const count = visibleCities(i).length;
    el("filterCount").textContent = `${count} of ${CITIES.length} cities shown`;
  }

  /* ---------- Zoom / pan ---------- */
  const ZOOM_LIMITS = { min: 1, max: 4.5 };
  function clampZoomState(z) {
    const k = clamp(z.k, ZOOM_LIMITS.min, ZOOM_LIMITS.max);
    if (k <= 1.001) return { k: 1, tx: 0, ty: 0 };
    return {
      k,
      tx: clamp(z.tx, MAP.W * (1 - k), 0),
      ty: clamp(z.ty, MAP.H * (1 - k), 0)
    };
  }
  function applyZoomTransform() {
    const { k, tx, ty } = state.zoom;
    el("mapWorld").setAttribute("transform", `translate(${tx.toFixed(2)} ${ty.toFixed(2)}) scale(${k.toFixed(4)})`);
    updateMarkerScales();
    const showOverview = k > 1.06 || !!state.focusCityId;
    el("overviewBtn").hidden = !showOverview;
  }
  function cancelZoomAnim() {
    if (state.zoomAnim) { cancelAnimationFrame(state.zoomAnim); state.zoomAnim = null; }
  }
  function animateZoom(target, duration = 380) {
    cancelZoomAnim();
    const dst = clampZoomState(target);
    if (prefersReducedMotion() || duration <= 0) {
      state.zoom = dst;
      applyZoomTransform();
      return;
    }
    const from = { k: state.zoom.k, tx: state.zoom.tx, ty: state.zoom.ty };
    const start = performance.now();
    const step = (now) => {
      const t = clamp((now - start) / duration, 0, 1);
      const e = 1 - Math.pow(1 - t, 3);
      state.zoom = {
        k: lerp(from.k, dst.k, e),
        tx: lerp(from.tx, dst.tx, e),
        ty: lerp(from.ty, dst.ty, e)
      };
      applyZoomTransform();
      if (t < 1) state.zoomAnim = requestAnimationFrame(step);
      else {
        state.zoom = dst;
        state.zoomAnim = null;
        applyZoomTransform();
        renderMarkers(state.dateIndex);
      }
    };
    state.zoomAnim = requestAnimationFrame(step);
  }
  function zoomAround(cx, cy, factor, animate = false) {
    const cur = state.zoom;
    const newK = clamp(cur.k * factor, ZOOM_LIMITS.min, ZOOM_LIMITS.max);
    const next = clampZoomState({ k: newK, tx: cx - (cx - cur.tx) * (newK / cur.k), ty: cy - (cy - cur.ty) * (newK / cur.k) });
    if (next.k <= 1.001) state.focusCityId = null;
    if (animate) animateZoom(next, 250);
    else { cancelZoomAnim(); state.zoom = next; applyZoomTransform(); hideCityTooltip(); renderMarkers(state.dateIndex); }
  }
  function zoomToCity(cityId) {
    const pos = CITY_POS.get(cityId);
    if (!pos) return;
    const k = Math.max(2.7, state.zoom.k);
    const target = clampZoomState({ k, tx: 500 - k * pos.x, ty: 465 - k * pos.y });
    hideCityTooltip();
    animateZoom(target, 420);
  }
  function resetView(animate = true) {
    state.focusCityId = null;
    hideCityTooltip();
    if (animate) animateZoom({ k: 1, tx: 0, ty: 0 }, 420);
    else { cancelZoomAnim(); state.zoom = { k: 1, tx: 0, ty: 0 }; applyZoomTransform(); renderMarkers(state.dateIndex); }
  }
  function svgPointFromClient(clientX, clientY) {
    const svg = el("egyptMap");
    const ctm = svg.getScreenCTM && svg.getScreenCTM();
    if (!ctm) return { x: 500, y: 465 };
    const p = svg.createSVGPoint();
    p.x = clientX; p.y = clientY;
    const q = p.matrixTransform(ctm.inverse());
    return { x: q.x, y: q.y };
  }

  function selectCity(cityId, opts = {}) {
    if (!CITY_BY_ID.has(cityId)) return;
    state.cityId = cityId;
    if (opts.zoom) {
      state.focusCityId = cityId;
      zoomToCity(cityId);
    } else if (opts.resetZoom) {
      resetView(true);
    }
    if (opts.spotlightMonth !== undefined) state.spotlightMonth = opts.spotlightMonth;
    else if (!opts.keepSpotlight) state.spotlightMonth = null;
    hideCityTooltip();
    renderMap();
    updateAtmosphere();
    renderExplorer();
    renderSparkline();
    if (opts.pulse !== false) pulseScene();
  }
  function setLayer(layerId) {
    if (!LAYERS[layerId] || state.layer === layerId) return;
    state.layer = layerId;
    $$("#layerPills button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.layer === layerId)));
    hideCityTooltip();
    renderMap();
  }
  function setFilter(filterId) {
    state.filter = filterId;
    $$("#filterPills button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.filter === filterId)));
    hideCityTooltip();
    const i = state.dateIndex;
    const matches = visibleCities(i);
    if (filterId !== "all" && matches.length && !matches.some((c) => c.id === state.cityId)) {
      selectCity(matches[0].id, { zoom: false });
      return;
    }
    renderMap();
  }

  function bindMapControls() {
    $$("#layerPills button").forEach((b) => b.addEventListener("click", () => setLayer(b.dataset.layer)));
    $$("#filterPills button").forEach((b) => b.addEventListener("click", () => setFilter(b.dataset.filter)));
    el("zoomInBtn").addEventListener("click", () => zoomAround(500, 465, 1.38, true));
    el("zoomOutBtn").addEventListener("click", () => zoomAround(500, 465, 1 / 1.38, true));
    el("zoomResetBtn").addEventListener("click", () => resetView(true));
    el("overviewBtn").addEventListener("click", () => resetView(true));

    const stage = el("mapStage");
    let drag = null;
    stage.addEventListener("pointerdown", (e) => {
      if (e.button != null && e.button !== 0) return;
      if (e.target.closest && e.target.closest(".city-marker")) return;
      if (state.zoom.k <= 1.01) return;
      cancelZoomAnim();
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, tx: state.zoom.tx, ty: state.zoom.ty, moved: false };
      try { stage.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    stage.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 4) return;
      drag.moved = true;
      stage.classList.add("dragging");
      hideCityTooltip();
      const k = state.zoom.k;
      state.zoom = clampZoomState({
        k,
        tx: drag.tx + dx / svgScaleCache,
        ty: drag.ty + dy / svgScaleCache
      });
      applyZoomTransform();
    });
    const endDrag = (e) => {
      if (!drag || (e && e.pointerId != null && e.pointerId !== drag.id)) return;
      drag = null;
      stage.classList.remove("dragging");
    };
    stage.addEventListener("pointerup", endDrag);
    stage.addEventListener("pointercancel", endDrag);
    stage.addEventListener("lostpointercapture", endDrag);
    stage.addEventListener("wheel", (e) => {
      e.preventDefault();
      const pt = svgPointFromClient(e.clientX, e.clientY);
      const factor = clamp(Math.exp(-e.deltaY * 0.0014), 0.78, 1.28);
      zoomAround(pt.x, pt.y, factor, false);
    }, { passive: false });
  }

  /* ---------- Derived localized weather scene ---------- */
  function citySeed(cityId) {
    let s = 0;
    for (let i = 0; i < cityId.length; i++) s = (s * 31 + cityId.charCodeAt(i)) % 997;
    return s;
  }
  function sceneTargetFor(city, i) {
    const om = city.daily.openMeteo;
    const tmax = om.tmax[i], tmin = om.tmin[i], rain = om.rain[i];
    const hour = effectiveHour();
    const temp = hourlyTemp(hour, tmin, tmax);
    const dtr = tmax != null && tmin != null ? tmax - tmin : 12;
    const cond = condAt(city.id, i);
    const wind = windAt(city.id, i);
    let cloud = 0.07, rainV = 0, fog = 0, clear = 1;
    if (cond === "clear") { cloud = 0.06; clear = clamp(0.82 + (temp - 30) / 60, 0.6, 1); }
    else if (cond === "partly") { cloud = clamp(0.46 + (12 - dtr) / 30, 0.42, 0.62); clear = 0.24; }
    else if (cond === "rainy") { cloud = 0.92; clear = 0.04; rainV = clamp(0.5 + (rain || 0) / 10, 0.5, 1); }
    else if (cond === "windy") { cloud = 0.26; clear = 0.5; }
    else if (cond === "misty") { cloud = 0.55; clear = 0.1; fog = clamp(0.55 + (7.5 - dtr) / 18, 0.5, 0.9); }
    if (cond !== "rainy" && rain != null && rain > 0.05) {
      cloud = Math.max(cloud, 0.42);
      rainV = clamp(rain / 2, 0.08, 0.3);
    }
    if (cond === "misty" || cond === "partly") {
      if (dtr <= 9.5) fog = Math.max(fog, clamp((9.5 - dtr) / 14, 0.08, 0.34));
    }
    // Visual drift convention: mostly eastward, varied deterministically per city and day.
    const seed = citySeed(city.id);
    const windAngle = 0.2 + 0.34 * Math.sin(seed * 0.071 + i * 0.017) + 0.12 * Math.sin(i * 0.11 + 1.3);
    return {
      hour,
      cloud,
      rain: rainV,
      fog,
      wind: clamp(wind / 34, 0.04, 1),
      windAngle,
      tempNorm: clamp((temp - 8) / 38, 0, 1),
      clear
    };
  }

  function updateScene() {
    if (!scene) return;
    const city = getCity(state.cityId);
    const i = state.dateIndex;
    const om = city.daily.openMeteo;
    const tmax = om.tmax[i], tmin = om.tmin[i], rain = om.rain[i];
    const cond = condAt(city.id, i);
    const meta = COND_META[cond];
    const hour = effectiveHour();
    const temp = hourlyTemp(hour, tmin, tmax);
    const phase = PHASES[phaseForHour(hour)];
    scene.setTarget(sceneTargetFor(city, i));
    el("sceneCity").textContent = city.name;
    el("sceneSub").textContent = `${phase.chip} · ${fmtDate(i)} · ${fmtTemp(temp)}`;
    el("sceneCondition").textContent = meta.long;
    setIcon(el("sceneConditionIconUse"), meta.icon);
    el("sceneConditionNote").textContent = meta.sceneNote;
    el("sceneTmax").textContent = fmtTemp(tmax);
    el("sceneTmin").textContent = fmtTemp(tmin);
    el("sceneRain").textContent = fmtRain(rain);
    el("sceneWind").textContent = `${fmtNum(windAt(city.id, i), 1)} km/h`;
  }

  function pulseScene() {
    if (prefersReducedMotion()) return;
    const wrap = el("sceneWrap");
    if (!wrap || !wrap.animate) return;
    wrap.animate([
      { transform: "scale(0.982)", opacity: 0.8 },
      { transform: "scale(1)", opacity: 1 }
    ], { duration: 460, easing: "cubic-bezier(.2,.8,.2,1)" });
  }

  /* ---------- KPI quick-jump cards ---------- */
  const HEADLINE = DATA.meta.counts.headline;
  function cityIdByName(name) {
    const c = CITIES.find((x) => x.name === name);
    return c ? c.id : null;
  }
  function buildKpis() {
    const monthLong = MONTHS_LONG[Math.max(0, MONTHS_SHORT.indexOf(HEADLINE.largestAnomalyMonth))] || HEADLINE.largestAnomalyMonth;
    const cards = [
      {
        jump: "hottest", label: "Hottest mean Tmax", icon: "#i-sun", color: "#ff9a62",
        value: fmtNum(HEADLINE.hottestMeanTmax, 2), unit: "°C",
        sub: `${HEADLINE.hottestCity} · Open-Meteo mean daily max, 2005–2008`
      },
      {
        jump: "coolest", label: "Coolest mean Tmax", icon: "#i-cloud", color: "#7fd3ff",
        value: fmtNum(HEADLINE.coolestMeanTmax, 2), unit: "°C",
        sub: `${HEADLINE.coolestCity} · Mediterranean moderation on the coast`
      },
      {
        jump: "wettest", label: "Wettest city", icon: "#i-rain", color: "#6fe0d0",
        value: fmtNum(HEADLINE.wettestTotalRain, 1), unit: "mm",
        sub: `${HEADLINE.wettestCity} · total Open-Meteo rain across 2005–2008`
      },
      {
        jump: "anomaly", label: "Largest warm anomaly", icon: "#i-compare", color: "#ffd166",
        value: fmtSigned(HEADLINE.largestAnomaly, 2), unit: "°C",
        sub: `${HEADLINE.largestAnomalyCity} · ${monthLong} monthly mean vs Wikipedia normal`
      }
    ];
    el("kpiStrip").innerHTML = cards.map((c) =>
      `<button type="button" class="kpi-card" data-jump="${c.jump}" style="--kpi-color:${c.color}" ` +
      `aria-label="${esc(c.label)}: ${esc(c.value)} ${esc(c.unit)}, ${esc(c.sub)}. Jump to details.">` +
      `<span class="kpi-top"><span>${esc(c.label)}</span>` +
      `<svg class="icon" aria-hidden="true"><use href="${c.icon}"></use></svg></span>` +
      `<span class="kpi-value">${esc(c.value)}<small>${esc(c.unit)}</small></span>` +
      `<span class="kpi-sub">${esc(c.sub)}</span>` +
      `<span class="kpi-jump" aria-hidden="true">Jump <svg class="icon" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg></span></button>`
    ).join("");
  }

  function scrollToSection(id) {
    const node = el(id);
    if (!node) return;
    node.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  }

  function setExplorerControls(source, metric) {
    if (source) state.explorerSource = source;
    if (metric) state.explorerMetric = metric;
    $$("#explorerSource button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.source === state.explorerSource)));
    $$("#explorerMetric button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.metric === state.explorerMetric)));
    renderExplorer();
  }

  function bindKpisAndHero() {
    el("kpiStrip").addEventListener("click", (e) => {
      const card = e.target.closest(".kpi-card");
      if (!card) return;
      const jump = card.dataset.jump;
      if (jump === "hottest") {
        const id = cityIdByName(HEADLINE.hottestCity);
        if (id) selectCity(id, { zoom: true });
        scrollToSection("mapSection");
      } else if (jump === "coolest") {
        const id = cityIdByName(HEADLINE.coolestCity);
        if (id) selectCity(id, { zoom: true });
        scrollToSection("mapSection");
      } else if (jump === "wettest") {
        setLayer("rain");
        const id = cityIdByName(HEADLINE.wettestCity);
        if (id) selectCity(id, { zoom: true });
        scrollToSection("mapSection");
      } else if (jump === "anomaly") {
        const id = cityIdByName(HEADLINE.largestAnomalyCity);
        const monthIdx = MONTHS_SHORT.indexOf(HEADLINE.largestAnomalyMonth);
        setExplorerControls("Open-Meteo", "tmax");
        if (id) selectCity(id, { zoom: false, spotlightMonth: monthIdx >= 0 ? monthIdx : null });
        scrollToSection("explorerSection");
      }
    });
    el("heroMapBtn").addEventListener("click", () => scrollToSection("mapSection"));
  }

  /* ---------- Axis helpers ---------- */
  function niceStep(raw) {
    if (!(raw > 0)) return 1;
    const pow = Math.pow(10, Math.floor(Math.log10(raw)));
    const f = raw / pow;
    const nf = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
    return nf * pow;
  }
  function niceDomain(min, max, opts = {}) {
    const count = opts.count || 4;
    let lo = Number(min), hi = Number(max);
    if (!Number.isFinite(lo) || !Number.isFinite(hi)) { lo = 0; hi = 1; }
    if (opts.startAtZero) lo = 0;
    if (hi - lo < 1e-9) hi = lo + (opts.startAtZero ? 1 : Math.max(1, Math.abs(lo) * 0.12));
    const step = niceStep((hi - lo) / count);
    const nlo = opts.startAtZero ? 0 : Math.floor(lo / step) * step;
    const nhi = Math.ceil(hi / step) * step;
    const ticks = [];
    const n = Math.max(1, Math.round((nhi - nlo) / step));
    for (let i = 0; i <= n; i++) ticks.push(round(nlo + i * step, 6));
    return { min: nlo, max: nhi, ticks, step };
  }
  function toggleClassByData(selector, attr, value) {
    $$(selector).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset[attr] === value)));
  }

  /* ---------- Timeline & Tmax sparkline ---------- */
  const SPARK_H = 192;
  let sparkGeom = null;

  function linePathFrom(data, xOf, yOf) {
    let d = "";
    let pen = false;
    for (let j = 0; j < data.length; j++) {
      const v = data[j];
      if (v == null) { pen = false; continue; }
      d += `${pen ? "L" : "M"}${xOf(j).toFixed(1)} ${yOf(v).toFixed(1)} `;
      pen = true;
    }
    return d.trim();
  }

  function renderSparkline() {
    const svg = el("sparklineSvg");
    const city = getCity(state.cityId);
    const data = city.daily.openMeteo.tmax;
    const wrap = svg.parentElement;
    const W = Math.max(300, Math.round(wrap.clientWidth || svg.clientWidth || 900));
    const H = SPARK_H;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    el("sparkCity").textContent = city.name;
    el("sparkTooltip").hidden = true;

    const m = { l: 42, r: 12, t: 16, b: 26 };
    const plotW = W - m.l - m.r;
    const plotH = H - m.t - m.b;
    let lo = Infinity, hi = -Infinity;
    for (const v of data) if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    const dom = niceDomain(lo, hi, { count: 4 });
    const xOf = (j) => m.l + (j / (N_DAYS - 1)) * plotW;
    const yOf = (v) => m.t + (1 - (v - dom.min) / (dom.max - dom.min)) * plotH;

    // Alternating year bands for temporal orientation.
    [2005, 2006, 2007, 2008].forEach((year, yi) => {
      const a = DATES.indexOf(`${year}-01-01`);
      let b = year === 2008 ? N_DAYS - 1 : DATES.indexOf(`${year + 1}-01-01`) - 1;
      if (a < 0) return;
      if (yi % 2 === 1) {
        svg.appendChild(svgEl("rect", {
          x: xOf(a).toFixed(1), y: m.t, width: Math.max(0, xOf(b) - xOf(a)).toFixed(1), height: plotH,
          fill: "rgba(255,255,255,.026)"
        }));
      }
      const mid = DATES.indexOf(`${year}-07-01`);
      const label = svgEl("text", { x: xOf(mid < 0 ? a : mid).toFixed(1), y: H - 7, class: "spark-axis-label", "text-anchor": "middle" });
      label.textContent = String(year);
      svg.appendChild(label);
    });

    // Horizontal grid + temperature ticks.
    for (const tick of dom.ticks) {
      const y = yOf(tick);
      svg.appendChild(svgEl("line", { x1: m.l, y1: y.toFixed(1), x2: m.l + plotW, y2: y.toFixed(1), class: "spark-grid-line" }));
      const label = svgEl("text", { x: m.l - 8, y: (y + 3.6).toFixed(1), class: "spark-axis-label", "text-anchor": "end" });
      label.textContent = `${Math.round(tick)}°`;
      svg.appendChild(label);
    }
    [2006, 2007, 2008].forEach((year) => {
      const j = DATES.indexOf(`${year}-01-01`);
      if (j < 0) return;
      svg.appendChild(svgEl("line", {
        x1: xOf(j).toFixed(1), y1: m.t, x2: xOf(j).toFixed(1), y2: m.t + plotH, class: "spark-grid-line", opacity: "0.7"
      }));
    });

    const line = linePathFrom(data, xOf, yOf);
    const baseY = m.t + plotH;
    const areaD = `${line} L${xOf(N_DAYS - 1).toFixed(1)} ${baseY} L${xOf(0).toFixed(1)} ${baseY} Z`;
    svg.appendChild(svgEl("path", { d: areaD, class: "spark-area" }));
    svg.appendChild(svgEl("path", { d: line, class: "spark-line" }));

    // Hover guide and current-day marker.
    const hoverLine = svgEl("line", { id: "sparkHoverLine", class: "spark-marker-line", y1: m.t, y2: baseY, x1: 0, x2: 0, opacity: "0.45" });
    hoverLine.style.visibility = "hidden";
    svg.appendChild(hoverLine);

    const marker = svgEl("g", { id: "sparkMarker" });
    marker.appendChild(svgEl("line", { id: "sparkMarkerLine", class: "spark-marker-line", y1: m.t, y2: baseY, x1: 0, x2: 0 }));
    marker.appendChild(svgEl("circle", { id: "sparkMarkerDot", class: "spark-marker-dot", r: 4.5, cx: 0, cy: 0 }));
    const tag = svgEl("g", { id: "sparkMarkerTag" });
    tag.appendChild(svgEl("rect", { id: "sparkTagBg", class: "spark-label-bg", x: 0, y: 0, width: 10, height: 20, rx: 9 }));
    const tagText = svgEl("text", { id: "sparkTagText", class: "spark-label-text", x: 0, y: 0, "text-anchor": "middle" });
    tag.appendChild(tagText);
    marker.appendChild(tag);
    svg.appendChild(marker);

    // The SVG was rebuilt, so drop cached references to the old marker nodes.
    ["sparkHoverLine", "sparkMarker", "sparkMarkerLine", "sparkMarkerDot", "sparkTagBg", "sparkTagText"].forEach((id) => elCache.delete(id));

    sparkGeom = { W, H, m, plotW, plotH, dom, xOf, yOf, wrap, city };
    updateSparkMarker();
  }

  function updateSparkMarker() {
    if (!sparkGeom) return;
    const { xOf, yOf, m, plotW, city } = sparkGeom;
    const i = state.dateIndex;
    const data = city.daily.openMeteo.tmax;
    const v = data[i];
    el("sparklineSvg").setAttribute(
      "aria-label",
      `Daily Open-Meteo Tmax history for ${city.name}, 2005 to 2008. Selected day: ${fmtDate(i)}, ${fmtTemp(v)}.`
    );
    const line = el("sparkMarkerLine"), dot = el("sparkMarkerDot"), tag = el("sparkMarkerTag");
    if (!line || !dot || !tag) return;
    if (v == null) { line.style.display = "none"; dot.style.display = "none"; tag.style.display = "none"; return; }
    line.style.display = "";
    dot.style.display = "";
    tag.style.display = "";
    const x = xOf(i), y = yOf(v);
    [line, dot].forEach((n) => {
      if (n === line) { n.setAttribute("x1", x.toFixed(1)); n.setAttribute("x2", x.toFixed(1)); }
      else { n.setAttribute("cx", x.toFixed(1)); n.setAttribute("cy", y.toFixed(1)); }
    });
    const text = `${fmtDate(i)} · ${fmtTemp(v)}`;
    const bg = el("sparkTagBg"), txt = el("sparkTagText");
    txt.textContent = text;
    const tw = Math.max(72, text.length * 6.9 + 18);
    const tx = clamp(x - tw / 2, m.l, m.l + plotW - tw);
    let ty = y - 34;
    if (ty < 2) ty = y + 12;
    bg.setAttribute("x", tx.toFixed(1));
    bg.setAttribute("y", ty.toFixed(1));
    bg.setAttribute("width", tw.toFixed(1));
    txt.setAttribute("x", (tx + tw / 2).toFixed(1));
    txt.setAttribute("y", (ty + 13.8).toFixed(1));
  }

  function sparkIndexAtEvent(e) {
    if (!sparkGeom) return null;
    const svg = el("sparklineSvg");
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return null;
    const x = ((e.clientX - rect.left) / rect.width) * sparkGeom.W;
    if (x < sparkGeom.m.l - 8 || x > sparkGeom.m.l + sparkGeom.plotW + 8) return null;
    const idx = Math.round(((x - sparkGeom.m.l) / sparkGeom.plotW) * (N_DAYS - 1));
    return clamp(idx, 0, N_DAYS - 1);
  }

  function showSparkHover(e) {
    if (!sparkGeom) return;
    const idx = sparkIndexAtEvent(e);
    const tip = el("sparkTooltip");
    const hover = el("sparkHoverLine");
    if (idx == null) {
      tip.hidden = true;
      if (hover) hover.style.visibility = "hidden";
      return;
    }
    const city = sparkGeom.city;
    const om = city.daily.openMeteo;
    const cond = COND_META[condAt(city.id, idx)];
    if (hover) {
      const x = sparkGeom.xOf(idx).toFixed(1);
      hover.setAttribute("x1", x); hover.setAttribute("x2", x);
      hover.style.visibility = "visible";
    }
    tip.innerHTML =
      `<b>${esc(fmtDate(idx))} · ${esc(city.name)}</b>` +
      `<div class="tt-row"><span>Tmax</span><strong>${esc(fmtTemp(om.tmax[idx]))}</strong></div>` +
      `<div class="tt-row"><span>Tmin</span><strong>${esc(fmtTemp(om.tmin[idx]))}</strong></div>` +
      `<div class="tt-row"><span>Rain</span><strong>${esc(fmtRain(om.rain[idx]))}</strong></div>` +
      `<div class="tt-note">${esc(cond.filter)} (derived) · click to jump to this day</div>`;
    positionTipAt(sparkGeom.wrap, tip, e.clientX, e.clientY, 14, 14);
  }
  function hideSparkHover() {
    el("sparkTooltip").hidden = true;
    const hover = el("sparkHoverLine");
    if (hover) hover.style.visibility = "hidden";
  }

  function updateDateControls() {
    const i = state.dateIndex;
    el("dateSlider").value = i;
    el("dateSlider").style.setProperty("--fill", `${(i / (N_DAYS - 1)) * 100}%`);
    el("timelineDate").textContent = fmtDate(i);
    el("timelineDay").textContent = `Day ${(i + 1).toLocaleString("en-US")} of ${N_DAYS.toLocaleString("en-US")}`;
  }
  function updateDatePlayUi() {
    setIcon(el("datePlayIcon"), state.datePlaying ? "#i-pause" : "#i-play");
    const b = el("datePlayBtn");
    const label = state.datePlaying ? "Pause timeline" : "Play timeline";
    b.setAttribute("aria-label", label);
    b.setAttribute("title", label);
    b.setAttribute("aria-pressed", String(state.datePlaying));
  }
  function stopDatePlay() {
    if (state.dateTimer) { clearInterval(state.dateTimer); state.dateTimer = null; }
    state.datePlaying = false;
    updateDatePlayUi();
  }
  function startDatePlay() {
    if (state.datePlaying) return;
    state.datePlaying = true;
    updateDatePlayUi();
    state.dateTimer = setInterval(() => {
      const next = state.dateIndex + 2 >= N_DAYS ? 0 : state.dateIndex + 2;
      setDateIndex(next);
    }, 65);
  }
  function setDateIndex(index, opts = {}) {
    const i = clamp(Math.round(Number(index) || 0), 0, N_DAYS - 1);
    state.dateIndex = i;
    if (!opts.keepSpotlight) state.spotlightMonth = null;
    updateDateControls();
    hideCityTooltip();
    renderMap();
    updateAtmosphere();
    updateSparkMarker();
    updateMonthlyHighlight();
  }

  function bindTimeline() {
    el("dateSlider").addEventListener("input", (e) => {
      if (state.datePlaying) stopDatePlay();
      setDateIndex(Number(e.target.value));
    });
    el("datePlayBtn").addEventListener("click", () => {
      if (state.datePlaying) stopDatePlay();
      else startDatePlay();
    });
    const svg = el("sparklineSvg");
    svg.addEventListener("pointermove", showSparkHover);
    svg.addEventListener("pointerleave", hideSparkHover);
    svg.addEventListener("pointerdown", showSparkHover);
    svg.addEventListener("click", (e) => {
      const idx = sparkIndexAtEvent(e);
      if (idx == null) return;
      if (state.datePlaying) stopDatePlay();
      setDateIndex(idx);
      showSparkHover(e);
    });
  }

  /* ---------- Historical vs reference explorer ---------- */
  const SOURCE_INFO = {
    "Open-Meteo": { key: "openMeteo", label: "Open-Meteo", short: "Open-Meteo" },
    "NOAA": { key: "noaa", label: "NOAA GHCN-Daily", short: "NOAA" }
  };
  const METRIC_INFO = {
    tmax: { key: "tmax", label: "Tmax", title: "Monthly Tmax", unit: "°C", digits: 2, startAtZero: false, temp: true },
    tmin: { key: "tmin", label: "Tmin", title: "Monthly Tmin", unit: "°C", digits: 2, startAtZero: false, temp: true },
    rain: { key: "rain", label: "Rain", title: "Monthly rain", unit: "mm", digits: 2, startAtZero: true, temp: false }
  };

  function fmtMetricValue(metric, v) {
    if (v == null || Number.isNaN(v)) return "Missing";
    return metric === "rain" ? `${fmtNum(v, 2)} mm` : `${fmtNum(v, 2)} °C`;
  }
  function fmtMetricDiff(metric, v) {
    if (v == null || Number.isNaN(v)) return "—";
    return metric === "rain" ? `${fmtSigned(v, 2)} mm` : `${fmtSigned(v, 2)} °C`;
  }
  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }
  function addSvgText(parent, attrs, text) {
    const node = svgEl("text", attrs);
    node.textContent = text;
    parent.appendChild(node);
    return node;
  }

  let monthlyGeom = null;
  let monthlyPinned = false;

  function explorerDataset(city) {
    const si = SOURCE_INFO[state.explorerSource];
    const mi = METRIC_INFO[state.explorerMetric];
    const bucket = city.monthly[si.key] || {};
    const wiki = city.monthly.wiki;
    return {
      si, mi, obs: bucket[mi.key] || [], ref: wiki[mi.key] || [], diff: bucket[`${mi.key}Diff`] || [],
      valid: bucket[`${mi.key}Valid`] || [], expected: bucket[`${mi.key}Expected`] || [], low: bucket[`${mi.key}Low`] || [],
      period: [...new Set((wiki.period || []).filter(Boolean))].join(" / ") || "period not stated"
    };
  }

  function emptyChartMessage(svg, W, H, lines) {
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.appendChild(svgEl("rect", { x: 8, y: 8, width: W - 16, height: H - 16, rx: 16, fill: "rgba(255,255,255,.022)", stroke: "rgba(255,255,255,.08)" }));
    const baseY = H / 2 - (lines.length - 1) * 15;
    lines.forEach((line, idx) => {
      const node = svgEl("text", {
        x: W / 2, y: baseY + idx * 26, "text-anchor": "middle",
        fill: idx === 0 ? "#f8f1e0" : "rgba(248,241,224,.68)",
        "font-family": idx === 0 ? "var(--display)" : "var(--body)",
        "font-size": idx === 0 ? 21 : 12.5
      });
      node.textContent = line;
      svg.appendChild(node);
    });
  }

  function explorerNoteText(city, data) {
    const { si, mi, low } = data;
    const anyLow = low.some((v) => v === true);
    const missing = data.obs.some((v) => v == null);
    if (state.explorerSource === "NOAA" && !data.obs.some((v) => v != null)) {
      return `No usable NOAA monthly ${mi.label} series exists for ${city.name}; it is Open-Meteo only in the pipeline outputs.`;
    }
    let note = "Vertical gap = observed minus Wikipedia normal; differences are descriptive, not forecasts.";
    if (!mi.startAtZero) note += " Temperature axis starts above 0.";
    if (state.explorerSource === "NOAA" && (anyLow || missing)) {
      note += " NOAA coverage is incomplete for flagged months; empty bars mark missing data.";
    }
    return note;
  }

  function renderMonthlyChart() {
    const svg = el("monthlyChart");
    const wrap = svg.parentElement;
    const city = getCity(state.cityId);
    const data = explorerDataset(city);
    const { si, mi } = data;
    clearNode(svg);
    svg.style.height = "";
    monthlyGeom = null;
    el("monthlyTooltip").hidden = true;

    el("monthlyChartTitle").textContent = `${city.name} · ${mi.title}`;
    el("monthlyChartSub").textContent = `Observed 2005–2008 (${si.short}) vs Wikipedia normals · ${data.period}`;
    el("explorerNote").textContent = explorerNoteText(city, data);

    const W = Math.max(280, Math.round(wrap.clientWidth || svg.clientWidth || 760));
    const H = 306;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const hasObs = data.obs.some((v) => v != null);
    const hasRef = data.ref.some((v) => v != null);
    if (!hasObs || !hasRef) {
      const lines = state.explorerSource === "NOAA"
        ? [`No usable NOAA monthly series for ${city.name}`, "Cairo is Open-Meteo only in the pipeline outputs.", "Switch the source to Open-Meteo or pick another city."]
        : [`No monthly ${mi.label} data for ${city.name}`, "This comparison could not be built from the available rows."];
      emptyChartMessage(svg, W, H, lines);
      svg.setAttribute("aria-label", `No usable ${si.short} monthly ${mi.label} series for ${city.name}; it is Open-Meteo only in the pipeline outputs.`);
      return;
    }

    const m = { l: W < 430 ? 42 : 48, r: 12, t: 20, b: 40 };
    const plotW = W - m.l - m.r;
    const plotH = H - m.t - m.b;
    const bandW = plotW / 12;
    let lo = Infinity, hi = -Infinity;
    for (const v of [...data.obs, ...data.ref]) if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    const dom = niceDomain(lo, hi, { count: 5, startAtZero: mi.startAtZero });
    const yOf = (v) => m.t + (1 - (v - dom.min) / (dom.max - dom.min)) * plotH;
    const xOfMonth = (mi2) => m.l + (mi2 + 0.5) * bandW;
    const baseY = yOf(Math.max(dom.min, 0));

    const bandEl = svgEl("rect", { class: "mc-current-band", x: m.l, y: m.t - 6, width: bandW.toFixed(1), height: plotH + 12, rx: 9 });
    svg.appendChild(bandEl);

    for (const tick of dom.ticks) {
      const y = yOf(tick);
      svg.appendChild(svgEl("line", { x1: m.l, y1: y.toFixed(1), x2: m.l + plotW, y2: y.toFixed(1), class: "mc-grid" }));
      const label = mi.temp ? `${round(tick, 1)}°` : `${round(tick, 1)}`;
      addSvgText(svg, { x: m.l - 8, y: (y + 3.6).toFixed(1), class: "mc-axis-label", "text-anchor": "end" }, label);
    }
    if (dom.min < 0 && dom.max > 0) {
      svg.appendChild(svgEl("line", { x1: m.l, y1: yOf(0).toFixed(1), x2: m.l + plotW, y2: yOf(0).toFixed(1), class: "mc-zero" }));
    }
    if (mi.startAtZero) {
      svg.appendChild(svgEl("line", { x1: m.l, y1: baseY.toFixed(1), x2: m.l + plotW, y2: baseY.toFixed(1), class: "mc-zero" }));
    }

    const refW = clamp(bandW * 0.56, 8, 22);
    const obsW = clamp(bandW * 0.3, 4, 11);
    const monthLabels = [];
    for (let mo = 0; mo < 12; mo++) {
      const xc = xOfMonth(mo);
      const refV = data.ref[mo], obsV = data.obs[mo];
      if (refV != null) {
        const y = yOf(refV);
        svg.appendChild(svgEl("rect", {
          class: "mc-bar-reference", x: (xc - refW / 2).toFixed(1), y: y.toFixed(1),
          width: refW.toFixed(1), height: Math.max(0, baseY - y).toFixed(1), rx: 3
        }));
      }
      if (obsV != null) {
        const y = yOf(obsV);
        const bar = svgEl("rect", {
          class: "mc-bar-observed", x: (xc - obsW / 2).toFixed(1), y: y.toFixed(1),
          width: obsW.toFixed(1), height: Math.max(0, baseY - y).toFixed(1), rx: 2.5
        });
        bar.style.fill = "var(--accent)";
        svg.appendChild(bar);
        if (refV != null) {
          const yr = yOf(refV);
          if (Math.abs(yr - y) > 0.7) {
            svg.appendChild(svgEl("line", {
              class: "mc-gap-line", x1: xc.toFixed(1), x2: xc.toFixed(1), y1: y.toFixed(1), y2: yr.toFixed(1), "stroke-width": 1.6, "stroke-dasharray": "2 3"
            }));
          }
          svg.appendChild(svgEl("circle", { class: "mc-gap-dot", cx: xc.toFixed(1), cy: y.toFixed(1), r: 2.7 }));
        }
      }
      const sparse = bandW < 27;
      const label = addSvgText(
        svg,
        { x: xc.toFixed(1), y: H - 17, class: "mc-month-label", "text-anchor": "middle" },
        sparse && mo % 2 === 1 ? "" : MONTHS_SHORT[mo]
      );
      monthLabels.push({ node: label, month: mo });
    }

    for (let mo = 0; mo < 12; mo++) {
      svg.appendChild(svgEl("rect", {
        class: "mc-hit", x: (m.l + mo * bandW).toFixed(1), y: Math.max(0, m.t - 6).toFixed(1),
        width: bandW.toFixed(1), height: (plotH + 12).toFixed(1), "data-month": mo
      }));
    }

    const obsVals = data.obs.filter((v) => v != null);
    const aria = obsVals.length
      ? `${city.name} monthly ${mi.label}: ${si.short} observed 2005–2008 against Wikipedia normals (${data.period}), from ${fmtMetricValue(mi.key, Math.min(...obsVals))} in the coolest month to ${fmtMetricValue(mi.key, Math.max(...obsVals))} at peak. Month-by-month values are shown on hover or tap.`
      : `No usable ${si.short} monthly ${mi.label} series for ${city.name}.`;
    svg.setAttribute("aria-label", aria);

    monthlyGeom = { W, H, m, plotW, plotH, bandW, dom, yOf, xOfMonth, bandEl, monthLabels };
    updateMonthlyHighlight();
    if (state.spotlightMonth != null) {
      monthlyPinned = true;
      showMonthlyTooltip(state.spotlightMonth, null);
    }
  }

  function updateMonthlyHighlight() {
    if (!monthlyGeom) return;
    const hm = state.spotlightMonth != null ? state.spotlightMonth : DATE_PARTS[state.dateIndex].m;
    const g = monthlyGeom;
    g.bandEl.setAttribute("x", (g.m.l + hm * g.bandW).toFixed(1));
    for (const entry of g.monthLabels) entry.node.classList.toggle("current", entry.month === hm);
    if (monthlyPinned && state.spotlightMonth == null) {
      monthlyPinned = false;
      el("monthlyTooltip").hidden = true;
    }
  }

  function buildMonthlyTooltip(mo) {
    const city = getCity(state.cityId);
    const data = explorerDataset(city);
    const { mi, si } = data;
    const obsV = data.obs[mo], refV = data.ref[mo], diffV = data.diff[mo];
    const valid = data.valid[mo], expected = data.expected[mo], low = data.low[mo];
    const coverage = valid != null && expected != null ? `${fmtNum(valid, 0)} / ${fmtNum(expected, 0)} valid days${low ? " · low coverage" : ""}` : "not reported";
    return `<b>${esc(MONTHS_LONG[mo])} · ${esc(city.name)}</b>` +
      `<div class="tt-row"><span>Observed 2005–2008 · ${esc(si.short)}</span><strong>${esc(fmtMetricValue(mi.key, obsV))}</strong></div>` +
      `<div class="tt-row"><span>Wikipedia normal</span><strong>${esc(fmtMetricValue(mi.key, refV))}</strong></div>` +
      `<div class="tt-row"><span>Difference (obs − normal)</span><strong>${esc(fmtMetricDiff(mi.key, diffV))}</strong></div>` +
      `<div class="tt-row"><span>Coverage</span><strong>${esc(coverage)}</strong></div>` +
      `<div class="tt-note">Wikipedia period: ${esc(data.period)} · descriptive anomaly, not a forecast</div>`;
  }

  function showMonthlyTooltip(mo, e) {
    if (!monthlyGeom) return;
    const tip = el("monthlyTooltip");
    const wrap = el("monthlyChart").parentElement;
    tip.innerHTML = buildMonthlyTooltip(mo);
    if (e) {
      monthlyPinned = false;
      positionTipAt(wrap, tip, e.clientX, e.clientY, 16, 10);
    } else {
      const g = monthlyGeom;
      const svg = el("monthlyChart");
      const rect = svg.getBoundingClientRect();
      const gx = (g.xOfMonth(mo) / g.W) * rect.width + rect.left;
      const gy = ((g.m.t + g.plotH * 0.2) / g.H) * rect.height + rect.top;
      positionTipAt(wrap, tip, gx, gy, 16, 6);
    }
  }

  function bindExplorer() {
    $$("#explorerSource button").forEach((b) => b.addEventListener("click", () => {
      if (state.explorerSource === b.dataset.source) return;
      state.explorerSource = b.dataset.source;
      state.spotlightMonth = null;
      toggleClassByData("#explorerSource button", "source", state.explorerSource);
      renderExplorer();
    }));
    $$("#explorerMetric button").forEach((b) => b.addEventListener("click", () => {
      if (state.explorerMetric === b.dataset.metric) return;
      state.explorerMetric = b.dataset.metric;
      state.spotlightMonth = null;
      toggleClassByData("#explorerMetric button", "metric", state.explorerMetric);
      renderExplorer();
    }));
    const svg = el("monthlyChart");
    svg.addEventListener("pointermove", (e) => {
      if (!monthlyGeom) return;
      const hit = e.target.closest && e.target.closest(".mc-hit");
      if (!hit) return;
      const mo = Number(hit.getAttribute("data-month"));
      if (Number.isFinite(mo)) showMonthlyTooltip(mo, e);
    });
    svg.addEventListener("pointerleave", (e) => {
      // Touch taps trigger pointerleave right after pointerup; keep the tapped month readable.
      if (e.pointerType === "touch" && state.spotlightMonth == null) return;
      const tip = el("monthlyTooltip");
      if (state.spotlightMonth != null && monthlyGeom) {
        monthlyPinned = true;
        showMonthlyTooltip(state.spotlightMonth, null);
      } else {
        tip.hidden = true;
      }
    });
    svg.addEventListener("click", (e) => {
      if (!monthlyGeom) return;
      const hit = e.target.closest && e.target.closest(".mc-hit");
      if (!hit) { el("monthlyTooltip").hidden = true; return; }
      const mo = Number(hit.getAttribute("data-month"));
      if (Number.isFinite(mo)) showMonthlyTooltip(mo, e);
    });
  }

  /* ---------- City ledger ---------- */
  function renderLedger() {
    const city = getCity(state.cityId);
    const stats = cityStats.get(city.id);
    const yearly = city.yearly["Open-Meteo"] || { years: [], hotDays: [] };
    el("ledgerCity").textContent = city.name;
    const nDays = stats.n.toLocaleString("en-US");
    el("ledgerStats").innerHTML =
      `<div class="ledger-stat"><span>Mean Tmax</span><strong>${fmtNum(stats.meanTmax, 2)} °C</strong><em>Open-Meteo · ${nDays} days</em></div>` +
      `<div class="ledger-stat"><span>Mean Tmin</span><strong>${fmtNum(stats.meanTmin, 2)} °C</strong><em>Open-Meteo · ${nDays} days</em></div>` +
      `<div class="ledger-stat"><span>Total rain</span><strong>${fmtNum(stats.totalRain, 1)} mm</strong><em>Open-Meteo · 2005–2008</em></div>` +
      `<div class="ledger-stat"><span>Days &gt; ${HOT_THRESHOLD} °C</span><strong>${stats.hotDays.toLocaleString("en-US")} days</strong><em>from daily Tmax · 2005–2008</em></div>`;

    const years = yearly.years || [], hot = yearly.hotDays || [];
    const maxHot = Math.max(1, ...hot);
    el("hotDaysBars").innerHTML = years.map((y, k) => {
      const count = hot[k] == null ? 0 : hot[k];
      const pct = Math.max(2, (count / maxHot) * 100);
      return `<div class="hot-col" title="${y}: ${count} day${count === 1 ? "" : "s"} above ${HOT_THRESHOLD} °C (Open-Meteo)">` +
        `<span class="hot-count">${count}</span>` +
        `<div class="hot-track"><div class="hot-fill" style="height:${pct.toFixed(1)}%"></div></div>` +
        `<span class="hot-year">${y}</span></div>`;
    }).join("");

    const bias = city.bias;
    if (bias) {
      const sign = bias.noaaMinusOm > 0 ? "+" : bias.noaaMinusOm < 0 ? "−" : "";
      el("biasNote").innerHTML =
        `<strong>NOAA Tmax bias:</strong> NOAA averages ${sign}${fmtNum(Math.abs(bias.noaaMinusOm), 2)} °C versus Open-Meteo across ` +
        `${bias.n.toLocaleString("en-US")} paired days (${fmtNum(bias.noaaMean, 1)} °C vs ${fmtNum(bias.omMean, 1)} °C). ` +
        `<span class="tag">paired-day check</span>`;
    } else {
      el("biasNote").innerHTML =
        `<strong>No usable NOAA record:</strong> ${esc(city.name)} is Open-Meteo only in the pipeline outputs, so NOAA bias cannot be computed. ` +
        `<span class="tag">coverage gap</span>`;
    }
  }

  function renderExplorer() {
    renderMonthlyChart();
    renderLedger();
  }

  /* ---------- City comparison drawer ---------- */
  const COMPARE_MAX = 3;
  let compareLastFocus = null;
  let drawerCloseTimer = null;

  function compareSummary(city) {
    const stats = cityStats.get(city.id);
    const w = (city.monthly.wiki.tmax || []).filter((v) => v != null);
    const wikiMean = w.length ? w.reduce((a, b) => a + b, 0) / w.length : null;
    const years = city.yearly["Open-Meteo"] || { hotDays: [] };
    const hotVals = years.hotDays || [];
    const hotPerYear = hotVals.length ? hotVals.reduce((a, b) => a + (b || 0), 0) / hotVals.length : stats.hotDays / 4;
    return {
      meanTmax: stats.meanTmax, wikiMean,
      gap: wikiMean == null ? null : stats.meanTmax - wikiMean,
      totalRain: stats.totalRain, hotPerYear
    };
  }

  function renderComparePicker() {
    el("comparePicker").innerHTML = CITIES.map((c) => {
      const on = state.compareCities.includes(c.id);
      const disabled = !on && state.compareCities.length >= COMPARE_MAX;
      return `<button type="button" data-city="${c.id}" aria-pressed="${on}" ${disabled ? "disabled" : ""} ` +
        `style="--pick-color:${CITY_COLORS[c.id] || "#ffd166"}" title="${on ? `Remove ${esc(c.name)}` : disabled ? "Deselect a city first" : `Add ${esc(c.name)}`}">` +
        `<span class="pick-dot" aria-hidden="true"></span>${esc(c.name)}</button>`;
    }).join("");
  }

  function renderCompareChart() {
    const svg = el("compareChart");
    clearNode(svg);
    const W = Math.max(280, Math.round(svg.clientWidth || (svg.parentElement.clientWidth - 16) || 700));
    const H = 330;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const selected = state.compareCities.map((id) => CITY_BY_ID.get(id)).filter(Boolean);
    if (!selected.length) {
      emptyChartMessage(svg, W, H, ["No cities selected", "Pick up to three cities above to compare", "monthly Open-Meteo Tmax with Wikipedia normals."]);
      return;
    }
    const m = { l: 46, r: 16, t: 20, b: 36 };
    const plotW = W - m.l - m.r;
    const plotH = H - m.t - m.b;
    let lo = Infinity, hi = -Infinity;
    for (const c of selected) {
      for (const v of [...c.monthly.openMeteo.tmax, ...c.monthly.wiki.tmax]) {
        if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
      }
    }
    const dom = niceDomain(lo, hi, { count: 5 });
    const xOf = (mo) => m.l + (mo / 11) * plotW;
    const yOf = (v) => m.t + (1 - (v - dom.min) / (dom.max - dom.min)) * plotH;

    for (const tick of dom.ticks) {
      const y = yOf(tick);
      svg.appendChild(svgEl("line", { x1: m.l, y1: y.toFixed(1), x2: m.l + plotW, y2: y.toFixed(1), class: "cc-grid" }));
      addSvgText(svg, { x: m.l - 8, y: (y + 3.6).toFixed(1), class: "cc-axis", "text-anchor": "end" }, `${round(tick)}°`);
    }
    for (let mo = 0; mo < 12; mo++) {
      addSvgText(svg, { x: xOf(mo).toFixed(1), y: H - 13, class: "cc-month", "text-anchor": "middle" }, MONTHS_SHORT[mo]);
    }

    for (const city of selected) {
      const color = CITY_COLORS[city.id] || "#ffd166";
      const obs = city.monthly.openMeteo.tmax;
      const ref = city.monthly.wiki.tmax;
      const refD = linePathFrom(ref, xOf, yOf);
      const obsD = linePathFrom(obs, xOf, yOf);
      if (refD) svg.appendChild(svgEl("path", { d: refD, class: "cc-reference", stroke: color }));
      if (obsD) svg.appendChild(svgEl("path", { d: obsD, class: "cc-observed", stroke: color }));
      for (let mo = 0; mo < 12; mo++) {
        if (obs[mo] == null) continue;
        svg.appendChild(svgEl("circle", { class: "cc-dot", cx: xOf(mo).toFixed(1), cy: yOf(obs[mo]).toFixed(1), r: 3.2, fill: color }));
      }
    }
  }

  function renderCompareLegend() {
    const selected = state.compareCities.map((id) => CITY_BY_ID.get(id)).filter(Boolean);
    let html = selected.map((c) => `<span style="color:${CITY_COLORS[c.id] || "#ffd166"}"><span class="legend-line"></span><span style="color:var(--text)">${esc(c.name)}</span></span>`).join("");
    html += `<span><span class="legend-line dashed" style="color:var(--muted)"></span>Dashed = Wikipedia normal</span>`;
    el("compareLegend").innerHTML = html;
  }

  function renderCompareTable() {
    const selected = state.compareCities.map((id) => CITY_BY_ID.get(id)).filter(Boolean);
    if (!selected.length) {
      el("compareTableBody").innerHTML = `<tr><td colspan="6" style="font-family:var(--body);color:var(--muted);white-space:normal">No cities selected — pick up to three above.</td></tr>`;
      return;
    }
    el("compareTableBody").innerHTML = selected.map((c) => {
      const s = compareSummary(c);
      const color = CITY_COLORS[c.id] || "#ffd166";
      return `<tr><td><span class="city-key" style="background:${color}"></span>${esc(c.name)}</td>` +
        `<td>${fmtNum(s.meanTmax, 2)} °C</td>` +
        `<td>${s.wikiMean == null ? "—" : `${fmtNum(s.wikiMean, 2)} °C`}</td>` +
        `<td>${fmtMetricDiff("tmax", s.gap)}</td>` +
        `<td>${fmtNum(s.totalRain, 1)} mm</td>` +
        `<td>${fmtNum(s.hotPerYear, 1)}</td></tr>`;
    }).join("");
  }

  function renderCompare() {
    renderComparePicker();
    renderCompareChart();
    renderCompareLegend();
    renderCompareTable();
  }

  function toggleCompareCity(cityId) {
    const idx = state.compareCities.indexOf(cityId);
    if (idx >= 0) state.compareCities.splice(idx, 1);
    else if (state.compareCities.length < COMPARE_MAX) state.compareCities.push(cityId);
    else return;
    renderCompare();
  }

  function openCompare() {
    clearTimeout(drawerCloseTimer);
    renderCompare();
    compareLastFocus = document.activeElement;
    const drawer = el("compareDrawer");
    drawer.inert = false;
    drawer.setAttribute("aria-hidden", "false");
    el("drawerBackdrop").hidden = false;
    // Force a frame so the opening transition runs from the closed state.
    requestAnimationFrame(() => {
      drawer.classList.add("open");
      el("drawerBackdrop").classList.add("open");
    });
    document.body.classList.add("drawer-open");
    state.drawerOpen = true;
    setTimeout(() => { if (state.drawerOpen) el("closeCompareBtn").focus(); }, 70);
  }

  function closeCompare() {
    if (!state.drawerOpen) return;
    state.drawerOpen = false;
    const drawer = el("compareDrawer");
    drawer.classList.remove("open");
    el("drawerBackdrop").classList.remove("open");
    document.body.classList.remove("drawer-open");
    drawer.setAttribute("aria-hidden", "true");
    drawer.inert = true;
    clearTimeout(drawerCloseTimer);
    drawerCloseTimer = setTimeout(() => { if (!state.drawerOpen) el("drawerBackdrop").hidden = true; }, 340);
    if (compareLastFocus && typeof compareLastFocus.focus === "function") compareLastFocus.focus();
  }

  function trapDrawerFocus(e) {
    if (!state.drawerOpen || e.key !== "Tab") return;
    const drawer = el("compareDrawer");
    const focusables = $$("button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])", drawer)
      .filter((n) => !n.disabled && n.getClientRects().length > 0);
    if (!focusables.length) return;
    const first = focusables[0], last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || !drawer.contains(active))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (active === last || !drawer.contains(active))) { e.preventDefault(); first.focus(); }
  }

  function bindCompare() {
    el("openCompareBtn").addEventListener("click", openCompare);
    el("closeCompareBtn").addEventListener("click", closeCompare);
    el("drawerBackdrop").addEventListener("click", closeCompare);
    el("comparePicker").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-city]");
      if (!btn || btn.disabled) return;
      toggleCompareCity(btn.dataset.city);
    });
    document.addEventListener("keydown", (e) => {
      if (!state.drawerOpen) return;
      if (e.key === "Escape") { e.preventDefault(); closeCompare(); return; }
      trapDrawerFocus(e);
    });
    el("compareDrawer").inert = true;
  }

  /* ---------- Model & data summary ---------- */
  function renderSummary() {
    const meta = DATA.meta;
    const counts = meta.counts;
    const filesHtml = meta.files.map((f) => {
      const rowsLabel = f.rowsLabel || (f.rows != null ? `${Number(f.rows).toLocaleString("en-US")} rows` : "—");
      return `<div class="file-row"><code>${esc(f.path)}</code>` +
        `<span class="file-rows">${esc(rowsLabel)}</span>` +
        `<span class=\"file-role\">${esc(f.role)}</span></div>`;
    }).join("");
    const metricDefs = [
      ["Validation", counts.validationChecks, "automated checks passed"],
      ["Daily stack rows", Number(counts.dailyStackRows).toLocaleString("en-US"), "NOAA + Open-Meteo"],
      ["Open-Meteo rows", Number(counts.openMeteoRows).toLocaleString("en-US"), "10 cities × 1,461 days"],
      ["NOAA rows", Number(counts.noaaRows).toLocaleString("en-US"), "9 cities; Cairo unavailable"],
      ["Monthly comparisons", Number(counts.monthlyComparisonRows).toLocaleString("en-US"), "city × source × month"],
      ["Rejected slots", Number(counts.rejectedSlots).toLocaleString("en-US"), "removed by reconciliation"],
      ["Days covered", Number(counts.days).toLocaleString("en-US"), "2005-01-01 to 2008-12-31"],
      ["Hot-day threshold", `${counts.hotDayThreshold} °C`, "days with Tmax above threshold"]
    ];
    const metricsHtml = metricDefs.map(([label, val, sub]) =>
      `<div class="summary-metric"><b>${esc(val)}</b><span>${esc(label)} · ${esc(sub)}</span></div>`
    ).join("");
    const sourcesHtml = meta.sources.map((s) =>
      `<li><strong>${esc(s.name)}:</strong> ${esc(s.role)}</li>`
    ).join("");
    const rulesHtml =
      `<li><strong>Derived rules in this dashboard:</strong> hourly temperature interpolates from Tmin at 05:00 to Tmax at 15:00 and cools overnight; ` +
      `condition classifier: rain ≥ 0.5 mm → rainy, wind proxy ≥ 16 → windy, diurnal range ≤ 7.5 °C → misty, ≤ 12 °C → partly cloudy, else clear; ` +
      `wind proxy = clamp(2 + 2.2 × |day ΔTmax| + 0.45 × diurnal range, 0, 60) km/h, with wind direction as a visual drift convention; ` +
      `heat glows, cloud cover, mist, rain intensity and sun/moon positions are visual approximations, not measurements.</li>`;
    const disclosuresHtml = meta.disclosures.map((d) => `<li>${esc(d)}</li>`).join("") + rulesHtml;

    el("summaryBody").innerHTML =
      `<div class="summary-col"><h3>Pipeline files used</h3><div class="file-list">${filesHtml}</div></div>` +
      `<div class="summary-col"><h3>At a glance</h3><div class="summary-metrics">${metricsHtml}</div>` +
      `<h3 style="margin-top:16px">Three sources</h3><ul class="disclosure-list">${sourcesHtml}</ul></div>` +
      `<div class="summary-col"><h3>Derived fields &amp; limitations</h3><ul class="disclosure-list">${disclosuresHtml}</ul></div>`;
  }

  function bindGlobal() {
    el("openSummaryBtn").addEventListener("click", () => {
      const summary = el("dataSummary");
      summary.open = true;
      scrollToSection("dataSummary");
      const summaryEl = summary.querySelector("summary");
      if (summaryEl) summaryEl.focus({ preventScroll: true });
    });
    document.addEventListener("pointerdown", (e) => {
      const tip = el("monthlyTooltip");
      if (!tip || tip.hidden || state.spotlightMonth != null) return;
      if (!e.target.closest || !e.target.closest("#monthlyChart")) tip.hidden = true;
    });
    let resizeTimer = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        measureMapScale();
        renderMarkers(state.dateIndex);
        renderSparkline();
        renderMonthlyChart();
        renderCompareChart();
      }, 140);
    });
  }

  /* ---------- Initialization ---------- */
  function init() {
    prepareDerived();
    buildMapBase();
    buildKpis();
    renderSummary();

    bindTimeControls();
    bindMapControls();
    bindKpisAndHero();
    bindTimeline();
    bindExplorer();
    bindCompare();
    bindGlobal();

    state.cityId = "aswan";
    state.dateIndex = DEFAULT_DATE_INDEX;
    updateDateControls();
    updateDatePlayUi();
    toggleClassByData("#explorerSource button", "source", state.explorerSource);
    toggleClassByData("#explorerMetric button", "metric", state.explorerMetric);

    el("heroCities").textContent = String(CITIES.length);
    el("heroDays").textContent = N_DAYS.toLocaleString("en-US");
    el("heroRows").textContent = Number(DATA.meta.counts.dailyStackRows).toLocaleString("en-US");

    measureMapScale();
    scene = typeof window.WeatherScene === "function" ? new window.WeatherScene(el("sceneCanvas")) : null;

    renderMap();
    updateAtmosphere();
    renderExplorer();
    renderSparkline();
    renderCompare();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();






