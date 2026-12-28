import { phonePreview } from './h5Dev.js'
import { amapProxy } from './amapProxy.js'
import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [vue(), phonePreview(), amapProxy(), tailwindcss()],
  build: {
    rolldownOptions: {
      input: {
        portal: fileURLToPath(new URL('./index.html', import.meta.url)),
        customer: fileURLToPath(new URL('./customer/index.html', import.meta.url)),
        customerPrototype: fileURLToPath(new URL('./prototype/customer/index.html', import.meta.url)),
        checkoutPrototype: fileURLToPath(new URL('./prototype/checkout/index.html', import.meta.url)),
        soundPrototype: fileURLToPath(new URL('./prototype/sound/index.html', import.meta.url)),
        echoPrototype: fileURLToPath(new URL('./prototype/echo/index.html', import.meta.url)),
        logsPrototype: fileURLToPath(new URL('./prototype/logs/index.html', import.meta.url)),
        accountsPrototype: fileURLToPath(new URL("./prototype/accounts/index.html", import.meta.url)),
        staffPrototype: fileURLToPath(new URL('./prototype/staff/index.html', import.meta.url)),
      },
    },
  },
  envDir: process.env.S5_VITE_DISABLE_DOTENV === '1' ? false : undefined,
  server: {
    proxy: {
      '/api/handoffs/ws': { target: process.env.VITE_JAVA_PROXY || 'http://127.0.0.1:8080', ws: true, changeOrigin: false },
      '/api': {
        target: process.env.VITE_JAVA_PROXY || 'http://127.0.0.1:8080',
        changeOrigin: true,
      },
    },
  },
})
