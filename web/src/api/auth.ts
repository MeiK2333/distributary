import { request, setToken } from './request'

interface TokenOut {
  access_token: string
}

export function login(username: string, password: string): Promise<void> {
  return request<TokenOut>('/api/auth/login', {
    method: 'POST',
    body: { username, password },
  }).then((data) => setToken(data.access_token))
}

export function register(username: string, password: string): Promise<void> {
  return request('/api/auth/register', { method: 'POST', body: { username, password } })
}
