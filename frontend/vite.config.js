import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import federation from '@originjs/vite-plugin-federation'

export default defineConfig({
  base: './',
  plugins: [
    vue(),
    federation({
      name: 'autosignin',
      filename: 'remoteEntry.js',
      exposes: { './Config': './Config.vue', './Page': './Page.vue' },
      shared: { vue: { requiredVersion: false, generate: false } },
    }),
  ],
  build: {
    target: 'esnext',
    outDir: '../plugins.v3/autosignin/dist/assets',
    assetsDir: '',
    emptyOutDir: true,
    rollupOptions: { input: './entry.js' },
  },
})
