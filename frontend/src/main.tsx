import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter'
import '@fontsource-variable/geist-mono'
import '@fontsource-variable/bricolage-grotesque'
import './styles/index.css'
import { applyLook } from './lib/look'
import App from './App'

applyLook()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
