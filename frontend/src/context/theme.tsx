import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

const Ctx = createContext({ dark: false, toggle: () => {} })
export const useTheme = () => useContext(Ctx)
const saved = () => { try { return localStorage.getItem('theme') } catch { return null } }

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [dark, setDark] = useState(() => (saved() ? saved() === 'dark' : window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false))
  useEffect(() => { document.documentElement.classList.toggle('dark', dark) }, [dark])
  const toggle = () => setDark((d) => { try { localStorage.setItem('theme', d ? 'light' : 'dark') } catch { /* private mode */ } return !d })
  return <Ctx.Provider value={{ dark, toggle }}>{children}</Ctx.Provider>
}
