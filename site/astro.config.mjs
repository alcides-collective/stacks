// The reading room is rendered on the server for every request: a claim's state depends on today's date,
// so a page built once would be wrong the next morning. The same process answers /search and /mcp.
import { defineConfig } from 'astro/config';
import node from '@astrojs/node';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = (p) => fileURLToPath(new URL(p, import.meta.url));
// A theme is a directory of Astro components (see src/themes/default). STACKS_THEME points at another one.
const theme = process.env.STACKS_THEME ? path.resolve(process.env.STACKS_THEME) : here('./src/themes/default');

export default defineConfig({
  output: 'server',
  adapter: node({ mode: 'standalone' }),
  server: { host: true, port: Number(process.env.PORT || 4321) },
  devToolbar: { enabled: false },
  build: { inlineStylesheets: 'never' },
  vite: {
    resolve: { alias: { '@theme': theme, '@lib': here('./src/lib') } },
    server: { fs: { allow: [here('.'), theme] } },
    build: { sourcemap: false, assetsInlineLimit: 0 },
  },
});
