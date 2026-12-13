import { fileURLToPath, URL } from "node:url";

import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

// 产物由 FastAPI 以 /static/ 提供，CSP 只允许同源脚本和样式：
// 不注入 modulepreload polyfill（内联脚本），资源一律输出为文件而不是 data: URL。
export default defineConfig({
  plugins: [vue()],
  base: "/static/",
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  build: {
    // 3a 阶段不覆盖旧前端；3b 切换到 "../app/web" 并清空旧产物。
    outDir: process.env.WEIQUAN_WEB_OUT ?? "dist",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    target: "es2022",
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
