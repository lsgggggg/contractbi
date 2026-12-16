import { defineConfig } from 'vitest/config';
export default defineConfig({
  test: { include: ['src/**/__tests__/**/*.{test,spec}.{ts,tsx}'],
    environment: 'node', pool: 'threads', maxWorkers: 1, fileParallelism: false, isolate: true }
});
