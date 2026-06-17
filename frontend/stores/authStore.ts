import { create } from 'zustand'

const TOKEN_KEY = 'dashboard_token'

type AuthState = {
  token: string | null
  setToken: (token: string) => void
  clearToken: () => void
}

export const useAuthStore = create<AuthState>(() => ({
  token: localStorage.getItem(TOKEN_KEY),
  setToken: (token) => {
    localStorage.setItem(TOKEN_KEY, token)
    useAuthStore.setState({ token })
  },
  clearToken: () => {
    localStorage.removeItem(TOKEN_KEY)
    useAuthStore.setState({ token: null })
  },
}))
