import { defineConfig } from 'astro/config'
import starlight from '@astrojs/starlight'
import starlightLinksValidator from 'starlight-links-validator'
import { guideLinks } from './src/guide-links.mjs'

// Served from GitHub Pages at the root of its own address. The address itself
// is set in the repository's Pages settings, not here.
export default defineConfig({
  site: 'https://docs.openoptimize.io',
  markdown: { remarkPlugins: [guideLinks] },
  integrations: [
    starlight({
      title: 'OpenOptimize guide',
      description: 'How to install OpenOptimize, build a brief and write against its score.',
      logo: { src: './src/assets/logo.svg', alt: '' },
      favicon: '/favicon.svg',
      social: [{ icon: 'github', label: 'GitHub', href: 'https://github.com/OpenOptimize/openoptimize' }],
      editLink: { baseUrl: 'https://github.com/OpenOptimize/openoptimize/edit/main/docs/guide/' },
      customCss: ['./src/styles/brand.css'],
      plugins: [starlightLinksValidator({ errorOnRelativeLinks: false })],
      sidebar: [
        { label: 'Start here', items: ['index', 'install'] },
        { label: 'Briefs', items: ['create-a-brief', 'read-a-brief', 'manage-briefs'] },
        { label: 'Writing', items: ['write', 'paste-and-export', 'share', 'google-docs'] },
        { label: 'Your team', items: ['people'] },
        { label: 'The score', items: ['score'] },
      ],
    }),
  ],
})
