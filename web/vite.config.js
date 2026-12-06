import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// En desarrollo (npm run dev) las llamadas a /api se redirigen al backend (puerto 28473).
// El servidor de desarrollo usa su propio puerto (5173): el 28473 ya lo ocupa el backend.
// En produccion (npm run build) el resultado se genera en ../frontend,
// que es la carpeta que ya sirve FastAPI.
export default defineConfig({
  plugins: [react()],
  base: "./",
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:28473",
    },
  },
  build: {
    outDir: "../frontend",
    emptyOutDir: true,
  },
});
