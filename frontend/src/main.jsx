import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './mantine.css'
import './app.css'
import './workspace-shell.css'
import './workspace-themes.css'
import App from './App.jsx'
import AppErrorBoundary from './components/AppErrorBoundary.jsx'
import { QueryClientProvider } from '@tanstack/react-query'
import { queryClient } from './api/queryClient'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AppErrorBoundary><App /></AppErrorBoundary>
    </QueryClientProvider>
  </StrictMode>,
)
