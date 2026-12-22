import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { viteSingleFile } from "vite-plugin-singlefile";

// 产物是单个 ../web/index.html（JS/CSS/图标全部内联），桌面模式由 bridge 注入 boot 脚本后交给 WebView2。
export default defineConfig({
  plugins: [vue(), viteSingleFile()],
  build: { outDir: "../web", emptyOutDir: false, assetsInlineLimit: 100000000 },
  server: { proxy: { "/api": "http://127.0.0.1:5000", "/data": "http://127.0.0.1:5000" } },
});
