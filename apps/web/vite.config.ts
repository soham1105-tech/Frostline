import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { VitePWA } from "vite-plugin-pwa";

// PWA/Workbox runtime caching pattern adapted from MIT-licensed ResQ AI (Team DevX).
export default defineConfig({
  server: {
    host: "127.0.0.1",
    port: 5173,
  },
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      includeAssets: ["frostline-mark.svg"],
      manifest: {
        name: "FROSTLINE — Himalayan Winter Disaster Intelligence",
        short_name: "FROSTLINE",
        description:
          "Predict. Prepare. Protect. Winter disaster intelligence and community resilience for Himalayan regions.",
        theme_color: "#82856C",
        background_color: "#F7F6F2",
        display: "standalone",
        scope: "/",
        start_url: "/",
        icons: [
          {
            src: "/frostline-mark.svg",
            sizes: "any",
            type: "image/svg+xml",
            purpose: "any maskable",
          },
        ],
      },
      workbox: {
        globPatterns: ["**/*.{js,css,html,ico,png,svg,woff2}"],
        runtimeCaching: [
          {
            urlPattern: /^https:\/\/api\.open-meteo\.com\/.*/i,
            handler: "NetworkFirst",
            options: {
              cacheName: "frostline-open-meteo-cache",
              expiration: { maxEntries: 60, maxAgeSeconds: 600 },
              networkTimeoutSeconds: 5,
            },
          },
          {
            urlPattern: /^https:\/\/server\.arcgisonline\.com\/ArcGIS\/rest\/services\/World_Topo_Map\/.*/i,
            handler: "CacheFirst",
            options: {
              cacheName: "frostline-topo-tiles-cache",
              expiration: { maxEntries: 500, maxAgeSeconds: 86400 },
            },
          },
          {
            urlPattern: /^https:\/\/tile\.openstreetmap\.org\/.*/i,
            handler: "CacheFirst",
            options: {
              cacheName: "frostline-osm-tiles-cache",
              expiration: { maxEntries: 500, maxAgeSeconds: 86400 },
            },
          },
        ],
      },
    }),
  ],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          "vendor-react": ["react", "react-dom", "@tanstack/react-query"],
          "vendor-leaflet": ["leaflet"],
          "vendor-three": ["three"],
          "vendor-i18n": ["i18next", "react-i18next"],
          "vendor-icons": ["lucide-react"],
        },
      },
    },
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
});
