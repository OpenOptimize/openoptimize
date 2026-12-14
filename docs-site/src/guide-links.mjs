// The guide is written with ordinary relative links to other pages (`install.md`),
// which work on GitHub. On the site each page is its own folder, so rewrite them.
import { visit } from 'unist-util-visit'

export function guideLinks() {
  return (tree, file) => {
    const fromIndex = /[\\/]index\.md$/.test(file.path ?? '')
    visit(tree, 'link', (node) => {
      const m = /^(?:\.\/)?([a-z0-9-]+)\.md(#.*)?$/.exec(node.url)
      if (m) node.url = `${fromIndex ? './' : '../'}${m[1] === 'index' ? '' : `${m[1]}/`}${m[2] ?? ''}`
    })
  }
}
