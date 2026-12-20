// Types for the spike 2 TypeScript files that import spike 1's pinned pages.
export interface Pin { url: string; fetched?: string; via?: string; sha256?: string; text?: string; error?: string }
export function safeCacheDir(dir: string, repo?: string): boolean
export function pageProblem(page: { sha256: string; fetched: string }, pin: Pin | undefined): string | null
export function pageTexts(urls: string[]): Record<string, Pin>
export function sha256(text: string): string
