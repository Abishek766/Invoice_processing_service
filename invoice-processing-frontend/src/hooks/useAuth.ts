import { useEffect, useState } from 'react'

export interface AuthUser {
  email: string
  loggedInAt: string
}

export function useAuth() {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  useEffect(() => {
    // Check if user is already logged in
    const authToken = localStorage.getItem('auth_token')
    if (authToken) {
      try {
        const userData = JSON.parse(authToken)
        setUser(userData)
      } catch (error) {
        console.error('Failed to parse auth token:', error)
        localStorage.removeItem('auth_token')
      }
    }
    setIsLoading(false)
  }, [])

  const logout = () => {
    localStorage.removeItem('auth_token')
    setUser(null)
  }

  return {
    user,
    isLoading,
    isAuthenticated: user !== null,
    logout,
  }
}
