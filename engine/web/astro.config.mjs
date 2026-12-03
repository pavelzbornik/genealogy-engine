import { defineConfig } from 'astro/config';
import node from '@astrojs/node';

const isStatic = process.env.GENEALOGY_MODE === 'static';

export default defineConfig({
  trailingSlash: 'ignore',
  output: isStatic ? 'static' : 'server',
  outDir: isStatic ? (process.env.GENEALOGY_STATIC_OUT || './dist-static') : './dist',
  adapter: isStatic ? undefined : node({ mode: 'standalone' }),
  build: { format: 'directory' },
  server: {
    host: process.env.HOST || '127.0.0.1',
    port: Number(process.env.PORT || 4322),
  },
});
