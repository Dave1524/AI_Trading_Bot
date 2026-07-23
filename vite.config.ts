import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { configDefaults, defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  root: '.',
  publicDir: 'public',
  build: {
    outDir: 'dist',
  },
  server: {
    allowedHosts: ['host.docker.internal'],
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./frontend/test/setup.ts'],
    // Local git worktrees (.worktrees/, .claude/worktrees/) hold full repo copies
    // whose stale *.test.tsx files otherwise get swept into this run — inflating
    // the file count and failing on old snapshots. Exclude them so `npm run test:ui`
    // matches a clean CI checkout. See DOC-010 / memory: worktrees pollute vitest globs.
    exclude: [...configDefaults.exclude, '**/.worktrees/**', '**/worktrees/**'],
  },
})
