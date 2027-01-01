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
      title: 'OpenOptimize docs',
      description: 'How to install OpenOptimize, build a brief and write against its score.',
      // The wordmark replaces the title; the title stays as the link's
      // accessible name, so the images carry no alt text of their own.
      logo: {
        light: './src/assets/wordmark-light.svg',
        dark: './src/assets/wordmark-dark.svg',
        alt: '',
        replacesTitle: true,
      },
      favicon: '/favicon.svg',
      social: [{ icon: 'github', label: 'GitHub', href: 'https://github.com/OpenOptimize/openoptimize' }],
      editLink: { baseUrl: 'https://github.com/OpenOptimize/openoptimize/edit/main/docs/guide/' },
      customCss: ['./src/styles/brand.css'],
      components: { SocialIcons: './src/components/SocialIcons.astro' },
      plugins: [starlightLinksValidator({ errorOnRelativeLinks: false })],
      sidebar: [
        { label: 'Start here', items: ['index', 'install'] },
        { label: 'Your sites', items: ['sites', 'search-console', 'bing', 'google-analytics', 'crawlers', 'overview', 'opportunities', 'reports', 'site-pages', 'groups', 'changes', 'alerts', 'internal-links', 'indexing', 'web-vitals', 'share-figures', 'read-your-site'] },
        { label: 'Briefs', items: ['create-a-brief', 'read-a-brief', 'manage-briefs'] },
        { label: 'Writing', items: ['write', 'paste-and-export', 'publish-to-wordpress', 'share', 'google-docs'] },
        { label: 'Your workspace', items: ['people', 'usage', 'api', 'export-or-delete'] },
        { label: 'The score', items: ['score'] },
      ],
    }),
  ],
})
