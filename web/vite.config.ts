import {fileURLToPath} from "node:url";
import { defineConfig, searchForWorkspaceRoot } from "vite";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig(({command}) => ({
  base: command === "build" ? "/ui/" : "/",
  plugins: [tailwindcss()],
  server: {
    host: "127.0.0.1",
    fs: {allow: [searchForWorkspaceRoot(process.cwd()),fileURLToPath(new URL("../skills/productbrain-graph/",import.meta.url)),fileURLToPath(new URL("../docs/ANSWER_PROVIDER.md",import.meta.url))]},
    proxy: { "/api": {
      target: "http://127.0.0.1:8000", changeOrigin: true,
      configure(proxy) {
        proxy.on("proxyReq", (request) => {
          if (request.hasHeader("origin")) request.setHeader("origin", "http://127.0.0.1:8000");
        });
      },
    } },
  },
  build: { outDir: "../productbrain/static/modern", emptyOutDir: true, license: {fileName: "assets/third-party-licenses.md"} },
}));
