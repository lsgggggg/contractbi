import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({
  plugins: [react()], base: '/',
  server: { host: '127.0.0.1', proxy: { '/api': 'http://127.0.0.1:18080', '/session': 'http://127.0.0.1:18080', '/health': 'http://127.0.0.1:18080', '/capabilities': 'http://127.0.0.1:18080' } },
  build: { sourcemap: false, target: 'es2022' }
});
