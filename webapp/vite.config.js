import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import react from '@vitejs/plugin-react'

// Mini App раздаётся Flask-сервисом под /app/, поэтому base = '/app/'.
// Сборка кладётся в ../webapp_dist (коммитится в репо — на сервере Node не нужен).
export default defineConfig({
  base: '/app/',
  plugins: [svelte(), react({ include: /\.tsx$/ })],
  build: {
    outDir: '../webapp_dist',
    emptyOutDir: false, // Keep chunks used by previously opened cabinets.
    rollupOptions: {
      input: { index: 'index.html', 'import-incy': 'src/lib/import-incy.js' },
      preserveEntrySignatures: 'exports-only',
      output: {
        entryFileNames: chunk => chunk.name === 'import-incy'
          ? 'assets/import-incy-v1.js' : 'assets/[name]-[hash].js',
      },
    },
    target: 'es2018',
  },
})
