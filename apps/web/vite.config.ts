import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 前端构建产物由后端在 / 下直接托管；相对 base 让静态资源不依赖部署前缀。
export default defineConfig({
  base: './',
  plugins: [vue()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
})
