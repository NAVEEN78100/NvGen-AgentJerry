import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { Toaster } from 'sonner'
import App from './App'
import './index.css'
import { AuthProvider } from './lib/auth'
import { initTheme } from './lib/theme'

initTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <App />
        <Toaster position="bottom-right" toastOptions={{ style: { fontFamily: '"Public Sans Variable", system-ui', borderRadius: 12, background: 'rgb(var(--surface))', color: 'rgb(var(--ink))', borderColor: 'rgb(var(--line))' } }} />
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
)
