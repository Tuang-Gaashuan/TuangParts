// 外观：主题、主体色、字体、线宽、背景图。常量与算法从 4.x app.js 原样搬来，
// 这里直接吃 settings.json 的键（theme / accent / font_size / bg_* …），不再另存一份状态。
import { dataUrl } from "./api.js";

export const THEMES = {
  "light-blue": ["#f6f7f4", "#087461", "浅色"],
  "dark":       ["#15171c", "#5fd08c", "深色"],
  "green":      ["#edf2ec", "#0b6b41", "墨绿"],
  "orange":     ["#f6f0e7", "#a8541a", "暖橙"],
  "purple":     ["#f1eff7", "#5b3fc4", "紫色"],
};

const SC = '"Noto Sans SC","Source Han Sans SC","思源黑体 CN","PingFang SC","Microsoft YaHei UI","Microsoft YaHei",sans-serif';
export const FONT_STACKS = {
  system: '"Segoe UI Variable Text","Segoe UI",'+SC,
  notosc: SC,
  yahei: '"Microsoft YaHei UI","Microsoft YaHei",sans-serif',
  "yahei-light": '"Microsoft YaHei Light","Microsoft YaHei UI",sans-serif',
  microsoft: '"Microsoft YaHei UI","Microsoft YaHei",sans-serif',
  dengxian: '"DengXian","等线","Microsoft YaHei UI",sans-serif',
  simhei: '"SimHei","黑体","Microsoft YaHei UI",sans-serif',
  simsun: '"SimSun","宋体","Microsoft YaHei UI",serif',
  kaiti: '"KaiTi","楷体","STKaiti",serif',
  fangsong: '"FangSong","仿宋","STFangsong",serif',
  stxihei: '"STXihei","华文细黑","Microsoft YaHei UI",sans-serif',
  stsong: '"STSong","华文宋体","SimSun",serif',
  youyuan: '"YouYuan","幼圆","Microsoft YaHei UI",sans-serif',
  segoe: '"Segoe UI Variable Text","Segoe UI","Microsoft YaHei UI",sans-serif',
  bahnschrift: '"Bahnschrift","Microsoft YaHei UI",sans-serif',
  cascadia: '"Cascadia Code","Cascadia Mono","Microsoft YaHei UI",monospace',
  mono: '"Cascadia Mono","Cascadia Code",Consolas,monospace',
  consolas: '"Consolas","Cascadia Mono","Microsoft YaHei UI",monospace',
};
export const FONT_NAMES = [
  ["system", "自动 · 思源黑体 / 雅黑"], ["notosc", "Noto Sans SC · 中文黑体"], ["yahei", "微软雅黑"], ["yahei-light", "微软雅黑 Light"],
  ["dengxian", "等线 DengXian"], ["simhei", "黑体 SimHei"], ["simsun", "宋体 SimSun"], ["kaiti", "楷体 KaiTi"],
  ["fangsong", "仿宋 FangSong"], ["stxihei", "华文细黑"], ["stsong", "华文宋体"], ["youyuan", "幼圆"],
  ["segoe", "Segoe UI"], ["bahnschrift", "Bahnschrift（工程感）"], ["cascadia", "Cascadia Code（等宽）"],
  ["consolas", "Consolas（等宽）"],
];

export const HEADING_STACKS = {
  auto: '"Segoe UI Variable Display",'+SC,
  notosc: SC,
  notoserif: '"Noto Serif SC","Source Han Serif SC","思源宋体 CN","STZhongsong","华文中宋",'+SC,
  stzhongsong: '"STZhongsong","华文中宋","SimSun",serif',
  stsong: '"STSong","华文宋体","SimSun",serif',
  simsun: '"SimSun","宋体",serif',
  stxihei: '"STXihei","华文细黑","Microsoft YaHei UI",sans-serif',
  stkaiti: '"STKaiti","华文楷体","KaiTi",serif',
  simhei: '"SimHei","黑体","Microsoft YaHei UI",sans-serif',
  youyuan: '"YouYuan","幼圆","Microsoft YaHei UI",sans-serif',
  lisu: '"LiSu","隶书","SimSun",serif',
  sthupo: '"STHupo","华文琥珀","Microsoft YaHei UI",sans-serif',
  bahnschrift: '"Bahnschrift","Microsoft YaHei UI",sans-serif',
  mono: '"Cascadia Mono","Cascadia Code",Consolas,monospace',
};
export const HEADING_NAMES = [
  ["auto", "自动 · 中文黑体"], ["notosc", "Noto Sans SC · 中文黑体"], ["notoserif", "Noto Serif SC · 中文宋体"], ["stzhongsong", "华文中宋"], ["stsong", "华文宋体"],
  ["simsun", "宋体"], ["stxihei", "华文细黑"], ["stkaiti", "华文楷体"], ["simhei", "黑体"], ["youyuan", "幼圆"],
  ["lisu", "隶书"], ["sthupo", "华文琥珀"], ["bahnschrift", "Bahnschrift"], ["mono", "等宽（数据感）"],
];

export const ACCENTS = [
  ["", "跟随主题"], ["#3fbf7f", "信号绿"], ["#2fb3a8", "青碧"], ["#3f9ee8", "天蓝"], ["#5b7bf0", "靛蓝"],
  ["#9a6bff", "紫"], ["#e06bb0", "玫红"], ["#d9a441", "琥珀"], ["#e8834a", "橙"], ["#e2645c", "珊瑚"],
  ["#7e8c93", "石墨"],
];

export const COMBOS = [
  { id: "station", name: "仪器台 · 深", theme: "dark", accent: "" },
  { id: "midnight", name: "极夜 · 青", theme: "dark", accent: "#2fb3a8" },
  { id: "blueprint", name: "蓝图 · 蓝", theme: "dark", accent: "#3f9ee8" },
  { id: "neon", name: "暗夜 · 紫", theme: "dark", accent: "#9a6bff" },
  { id: "amber", name: "琥珀 · 夜", theme: "dark", accent: "#d9a441" },
  { id: "paper", name: "纸白 · 松绿", theme: "light-blue", accent: "" },
  { id: "ink", name: "纸白 · 石墨", theme: "light-blue", accent: "#4d5a60" },
  { id: "steel", name: "浅灰 · 靛", theme: "light-blue", accent: "#5b7bf0" },
  { id: "rose", name: "浅暖 · 珊瑚", theme: "light-blue", accent: "#e2645c" },
  { id: "forest", name: "墨绿 · 深松", theme: "green", accent: "" },
  { id: "sand", name: "暖橙 · 琥珀", theme: "orange", accent: "" },
  { id: "plum", name: "柔紫 · 玫红", theme: "purple", accent: "#e06bb0" },
];

export function hexToRgb(hex) {
  let h = String(hex || "").replace("#", "").trim();
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  const n = parseInt(h || "3fbf7f", 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function relLuminance(r, g, b) {
  const f = (v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

function mixHex(hex, target, amount) {
  const [r1, g1, b1] = hexToRgb(hex);
  const [r2, g2, b2] = hexToRgb(target);
  const m = (a, b) => Math.round(a + (b - a) * amount);
  return "#" + [m(r1, r2), m(g1, g2), m(b1, b2)].map((v) => v.toString(16).padStart(2, "0")).join("");
}

function hexToRgba(hex, alpha) {
  hex = (hex || "#ffffff").replace("#", "").trim();
  if (hex.length === 3) hex = hex.split("").map((c) => c + c).join("");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
  if ([r, g, b].some(Number.isNaN)) return `rgba(255,255,255,${alpha})`;
  return `rgba(${r},${g},${b},${alpha})`;
}

// 亮色主题用深色文字，深色主题用浅色文字。用户选的颜色仍用于按钮和标记。
function readableColor(hex, bg, toward) {
  const surface = relLuminance(...hexToRgb(bg));
  for (let i = 0; i <= 20; i++) {
    const value = mixHex(hex, toward, i / 20);
    const lum = relLuminance(...hexToRgb(value));
    if ((Math.max(lum, surface) + 0.05) / (Math.min(lum, surface) + 0.05) >= 4.5) return value;
  }
  return toward;
}

function applyAccent(hex, dark) {
  const st = document.body.style;
  const keys = ["--accent", "--accent-2", "--accent-soft", "--accent-line", "--on-accent", "--ink", "--signal"];
  if (!hex) return keys.forEach((k) => st.removeProperty(k));
  const [r, g, b] = hexToRgb(hex);
  const lum = relLuminance(r, g, b);
  st.setProperty("--accent", hex);
  const lightFill = lum > 0.179;
  st.setProperty("--accent-2", mixHex(hex, lightFill ? "#ffffff" : "#000000", 0.14));
  st.setProperty("--accent-soft", `rgba(${r},${g},${b},0.12)`);
  st.setProperty("--accent-line", `rgba(${r},${g},${b},0.34)`);
  st.setProperty("--on-accent", lightFill ? "#000000" : "#ffffff");
  const ink = readableColor(hex, dark ? "#303440" : "#e2e9e6", dark ? "#ffffff" : "#000000");
  st.setProperty("--signal", ink);
  st.setProperty("--ink", ink);
}

export const FILL_SIZE = { cover: "cover", contain: "contain", stretch: "100% 100%", repeat: "auto", original: "auto" };

const bgCache = {};
let lastLook = null;

// 把一份外观设置（settings 的子集）套到页面上；背景图地址异步取到后会再套一次。
export function applyLook(s, previewUrl = "") {
  lastLook = s;
  const body = document.body;
  const root = document.documentElement;
  const theme = THEMES[s.theme] ? s.theme : "light-blue";
  body.setAttribute("data-theme", theme);
  root.style.colorScheme = theme === "dark" ? "dark" : "light";

  root.style.setProperty("--app-font-scale", String((s.font_size ?? 100) / 100));
  const face = FONT_STACKS[s.font_family] || FONT_STACKS.system;
  body.style.fontFamily = face;
  body.style.setProperty("--font-ui",face);
  body.style.setProperty("--num",'"Segoe UI Variable Text","Segoe UI",'+face);
  body.style.setProperty("--font-mono",'"Cascadia Mono","Cascadia Code",Consolas,'+face);
  body.dataset.type = s.font_family || "system";
  body.style.setProperty("--workspace-overlay-alpha", String((s.dark_strength ?? 72) / 100));
  const heading = HEADING_STACKS[s.heading_font] || "";
  if (heading) body.style.setProperty("--font-display", heading);
  else body.style.removeProperty("--font-display");
  root.style.setProperty("--hair", (Number(s.line_weight) || 1.5) + "px");
  body.dataset.stroke = String(Number(s.line_weight) || 1.5);
  body.classList.toggle("appearance-dark", theme === "dark");
  applyAccent(s.accent || "", theme === "dark");

  const layer = document.getElementById("bgLayer");
  const rel = previewUrl || s.background || "";
  body.classList.toggle("has-bg", !!rel);
  body.style.removeProperty("--card-bg");
  if (!rel) {
    Object.assign(layer.style, { backgroundImage: "", filter: "", opacity: "" });
    return;
  }
  if (!previewUrl && !(rel in bgCache)) {
    bgCache[rel] = "";
    dataUrl(rel).then((u) => {
      bgCache[rel] = u || "";
      if (u && lastLook?.background === rel) applyLook(lastLook);
    }).catch(() => {});
  }
  const source = previewUrl || bgCache[rel];
  Object.assign(layer.style, {
    backgroundImage: source ? `url('${source}')` : "",
    filter: `brightness(${s.bg_brightness ?? 100}%)`,
    opacity: String((s.bg_opacity ?? 100) / 100),
    backgroundSize: FILL_SIZE[s.bg_fill] || "cover",
    backgroundRepeat: s.bg_fill === "repeat" ? "repeat" : "no-repeat",
    backgroundPosition: "center center",
  });
  const card = getComputedStyle(body).getPropertyValue("--card").trim();
  body.style.setProperty("--card-bg", hexToRgba(card, (s.card_opacity ?? 100) / 100));
}

export function bgImage(rel) {
  return bgCache[rel] || "";
}
