import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
export default defineConfig({
 root:"portal",plugins:[vue()],
 build:{outDir:"../../community/portal",emptyOutDir:true,assetsInlineLimit:0,sourcemap:false}
});
