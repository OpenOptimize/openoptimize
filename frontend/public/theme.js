// Sets the app theme before the first paint, so System never flashes the wrong one. It has to be a
// file, not inline: the page's policy allows only scripts from its own origin. Keep it in step with
// readLook and resolveTheme in src/lib/look.ts (a test runs both).
var theme = 'system'
try {
  var saved = JSON.parse(localStorage.getItem('openoptimize.look') || 'null')
  if (saved && (saved.theme === 'light' || saved.theme === 'dark')) theme = saved.theme
} catch (e) {
  // Unreadable or blocked storage means nothing saved: System.
}
document.documentElement.dataset.theme = theme === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : theme
