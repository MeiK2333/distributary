import { request, setToken } from './request'

interface TokenOut {
  access_token: string
  username: string
}

export function login(username: string, password: string): Promise<string> {
  return request<TokenOut>('/api/auth/login', {
    method: 'POST',
    body: { username, password },
  }).then((data) => {
    setToken(data.access_token)
    return data.username
  })
}

export function register(username: string, password: string): Promise<void> {
  return request('/api/auth/register', { method: 'POST', body: { username, password } })
}
