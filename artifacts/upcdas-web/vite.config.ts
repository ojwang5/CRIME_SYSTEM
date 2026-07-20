import path from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const rawPort = process.env.PORT;
if (!rawPort) throw new Error('PORT environment variable is required but was not provided.');
const port = Number(rawPort);
if (Number.isNaN(port) || port <= 0) throw new Error(`Invalid PORT value: "${rawPort}"`);

const basePath = process.env.BASE_PATH ?? '/';

// Django UPCDAS server is always on port 8000
const DJANGO_ORIGIN = 'http://127.0.0.1:8000';

export default defineConfig({
  base: basePath,
  plugins: [react()],
  resolve: {
    alias: { '@': path.resolve(import.meta.dirname, 'src') },
  },
  root: path.resolve(import.meta.dirname),
  build: {
    outDir: path.resolve(import.meta.dirname, 'dist/public'),
    emptyOutDir: true,
  },
  server: {
    port,
    strictPort: true,
    host: '0.0.0.0',
    allowedHosts: true,
    // Proxy ALL requests through to Django, except Vite's own internals
    proxy: {
      '/': {
        target: DJANGO_ORIGIN,
        changeOrigin: true,
        selfHandleResponse: false,
        // ws: false — Django doesn't use WebSockets here
        bypass(req) {
          const url = req.url ?? '';
          // Let Vite handle its own HMR / module-graph paths
          if (
            url.startsWith('/@') ||
            url.startsWith('/__vite') ||
            url.startsWith('/node_modules/')
          ) {
            return url;
          }
          // Proxy everything else (/, /accounts/, /analytics/, /crimes/, /static/, etc.)
          return null;
        },
      },
    },
  },
  preview: {
    port,
    host: '0.0.0.0',
    allowedHosts: true,
  },
});
