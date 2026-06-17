import { API_BASE } from './client'

export async function login(username: string, password: string): Promise<{ access_token: string }> {
  const body = new URLSearchParams({ username, password })
  const response = await fetch(`${API_BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: body.toString(),
  })
  if (!response.ok) {
    throw new Error('Invalid credentials')
  }
  return response.json()
}
