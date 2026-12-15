import { defineCollection } from 'astro:content'
import { glob } from 'astro/loaders'
import { docsSchema } from '@astrojs/starlight/schema'

// The guide lives in docs/guide so it reads on GitHub as well as on the site.
export const collections = {
  docs: defineCollection({
    loader: glob({ pattern: '**/*.md', base: '../docs/guide' }),
    schema: docsSchema(),
  }),
}
