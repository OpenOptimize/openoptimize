// What to do when a site's firewall or bot protection keeps OpenOptimize out.
import { GUIDE } from '@/components/Shell'
import { plural } from '@/lib/sites'
import type { Site } from '@/lib/types'

export const AllowGuide = () => <a className="underline underline-offset-2" href={`${GUIDE}read-your-site/`} target="_blank" rel="noreferrer">Let OpenOptimize read your site</a>

/** Said even when every page was read in the end, as those were then paid for. */
export function TurnedAway({ site }: { site: Site }) {
  if (site.index_refused === 0) return null
  return <p className="text-[12.5px] text-(--over-fg)">The site blocked OpenOptimize from {plural(site.index_refused, 'page')}. <AllowGuide /></p>
}
