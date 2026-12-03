import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react-swc";
import { defineConfig, PluginOption } from "vite";

import sparkPlugin from "@github/spark/spark-vite-plugin";
import createIconImportProxy from "@github/spark/vitePhosphorIconProxyPlugin";
import { resolve } from 'path'

const projectRoot = process.env.PROJECT_ROOT || import.meta.dirname

// https://vite.dev/config/
const appPort = Number(process.env.COGNITIVE_APP_PORT || process.env.E2E_PORT || 5173)
const appHost = process.env.COGNITIVE_APP_HOST || '127.0.0.1'

export default defineConfig({
  base: process.env.GITHUB_ACTIONS ? '/_codex_/cognitive_app/' : '/',
  server: {
    host: appHost,
    port: Number.isInteger(appPort) && appPort > 0 ? appPort : 5173,
    strictPort: true,
  },
  plugins: [
    react(),
    tailwindcss(),
    // DO NOT REMOVE
    createIconImportProxy() as PluginOption,
    sparkPlugin({ port: appPort }) as PluginOption,
  ],
  resolve: {
    alias: {
      '@': resolve(projectRoot, 'src')
    }
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
});
