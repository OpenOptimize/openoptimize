import { copyFileSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import path from 'node:path'

const ROOT = path.resolve(import.meta.dirname, '..')
const BUILD_DIR = path.join(ROOT, '.build')
const DIST_DIR = path.join(ROOT, 'dist')
const APPS_SCRIPT_DIR = path.join(ROOT, 'appsscript')

function walkFiles(dir) {
  const out = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) out.push(...walkFiles(full))
    else out.push(full)
  }
  return out
}

const files = walkFiles(BUILD_DIR)
const css = files
  .filter((f) => f.endsWith('.css'))
  .map((f) => readFileSync(f, 'utf8'))
  .join('\n')
const js = files
  .filter((f) => f.endsWith('.js'))
  .map((f) => readFileSync(f, 'utf8'))
  .join('\n')

if (!js) {
  throw new Error(`No JS bundle found under ${BUILD_DIR}`)
}

const safeCss = css.replace(/<\/style/gi, '<\\/style')
const safeJs = js.replace(/<\/script/gi, '<\\/script')

const html = `<!doctype html>
<html lang="en" data-theme="light">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>OpenOptimize</title>
    <style>${safeCss}</style>
  </head>
  <body>
    <div id="root"></div>
    <script>${safeJs}</script>
  </body>
</html>
`

if (/<script[^>]+src=/i.test(html) || /<link[^>]+rel=["']stylesheet["']/i.test(html)) {
  throw new Error('sidebar.html must not reference external script or stylesheet files')
}

mkdirSync(DIST_DIR, { recursive: true })
writeFileSync(path.join(DIST_DIR, 'sidebar.html'), html, 'utf8')
copyFileSync(path.join(APPS_SCRIPT_DIR, 'Code.gs'), path.join(DIST_DIR, 'Code.gs'))
copyFileSync(path.join(APPS_SCRIPT_DIR, 'appsscript.json'), path.join(DIST_DIR, 'appsscript.json'))
rmSync(BUILD_DIR, { recursive: true, force: true })

console.log(`Built Google Docs add-on bundle (${Buffer.byteLength(html, 'utf8')} bytes) -> ${DIST_DIR}`)
