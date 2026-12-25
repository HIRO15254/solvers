// Build with the same React, Cryst, fonts and styles as the bundled Results page.
import { createRequire } from 'node:module';
import { readFile, writeFile, rename } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

const web = fileURLToPath(new URL('../../../../web/', import.meta.url));
const require = createRequire(join(web, 'package.json'));
const { build } = require('vite');
const { default: react } = require('@vitejs/plugin-react');
const html = fileURLToPath(new URL('six_monitor.html', import.meta.url));
const { output } = await build({
  root: fileURLToPath(new URL('.', import.meta.url)), configFile: false, publicDir: false, base: './', logLevel: 'warn',
  plugins: [react()], resolve: { alias: { react: join(web,'node_modules/react'), 'react-dom': join(web,'node_modules/react-dom') } },
  build: { write: false, assetsInlineLimit: Infinity, modulePreload: false,
    rolldownOptions: { input: html, output: { codeSplitting: false } } },
});
const script = output.find(f => f.type === 'chunk');
const css = output.find(f => f.fileName.endsWith('.css'));
if (!script || !css || output.some(f => f !== script && f !== css && !f.fileName.endsWith('.html'))) {
  throw new Error('Expected one standalone script and stylesheet');
}
const page = (await readFile(html, 'utf8'))
  .replace('<style>', () => `<style>${css.source}</style>\n<style>`)
  .replace(/<script type="module">[\s\S]*?<\/script>/, () => `<script type="module">${script.code.replace(/<\/script/gi, '<\\/script')}</script>`);
const dest = process.argv[2];
await writeFile(dest + '.building', page);
await rename(dest + '.building', dest);
