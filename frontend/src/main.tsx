import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { Toaster } from 'sonner'
import App from './App'
import { SessionProvider } from './context/session'
import { ThemeProvider, useTheme } from './context/theme'
import './index.css'
import { ApiError } from './lib/api'

const client = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, retry: (n, e) => n < 2 && (!(e instanceof ApiError) || e.status >= 500 || e.status === 0) } } })
const Toasts = () => <Toaster theme={useTheme().dark ? 'dark' : 'light'} position="bottom-right" closeButton toastOptions={{ style: { fontFamily: 'inherit' } }} />

createRoot(document.getElementById('root')!).render(<StrictMode><ThemeProvider><QueryClientProvider client={client}><BrowserRouter><SessionProvider><App /></SessionProvider></BrowserRouter><Toasts /></QueryClientProvider></ThemeProvider></StrictMode>)
