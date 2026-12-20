import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

const DUMMY_EMAIL = 'demo@invoiceprocessing.com'
const DUMMY_PASSWORD = 'Demo@12345'

export function Login() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const navigate = useNavigate()

  const handleLogin = (e: React.FormEvent) => {
    e.preventDefault()
    setError('')

    if (!email || !password) {
      setError('Please fill in all fields')
      return
    }

    // Validate credentials against dummy account
    if (email === DUMMY_EMAIL && password === DUMMY_PASSWORD) {
      // Store auth token in localStorage
      localStorage.setItem('auth_token', JSON.stringify({
        email,
        loggedInAt: new Date().toISOString(),
      }))
      navigate('/dashboard')
    } else {
      setError('Invalid email or password')
    }
  }

  const handleDemoFill = () => {
    setEmail(DUMMY_EMAIL)
    setPassword(DUMMY_PASSWORD)
    setError('')
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-blue-50 to-indigo-100 flex items-center justify-center p-4">
      <div className="w-full max-w-md">
        {/* Login Card */}
        <div className="bg-white rounded-lg shadow-xl p-8">
          {/* Header */}
          <div className="text-center mb-8">
            <div className="inline-flex items-center justify-center w-16 h-16 bg-indigo-100 rounded-full mb-4">
              <svg className="w-8 h-8 text-indigo-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            </div>
            <h1 className="text-3xl font-bold text-slate-900">Invoice Processing</h1>
            <p className="text-slate-600 mt-2">Automated Invoice Validation & Approval</p>
          </div>

          {/* Login Form */}
          <form onSubmit={handleLogin} className="space-y-5">
            {/* Email Field */}
            <div>
              <label htmlFor="email" className="block text-sm font-medium text-slate-700 mb-2">
                Email Address
              </label>
              <input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="Enter your email"
                className="w-full px-4 py-2 border border-slate-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-transparent outline-none transition"
              />
            </div>

            {/* Password Field */}
            <div>
              <label htmlFor="password" className="block text-sm font-medium text-slate-700 mb-2">
                Password
              </label>
              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="w-full px-4 py-2 border border-slate-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-transparent outline-none transition"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute right-3 top-2.5 text-slate-500 hover:text-slate-700"
                >
                  {showPassword ? (
                    <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 20 20">
                      <path d="M10 12a2 2 0 100-4 2 2 0 000 4z" />
                      <path fillRule="evenodd" d="M.458 10C1.732 5.943 5.522 3 10 3s8.268 2.943 9.542 7c-1.274 4.057-5.064 7-9.542 7S1.732 14.057.458 10zM14 10a4 4 0 11-8 0 4 4 0 018 0z" clipRule="evenodd" />
                    </svg>
                  ) : (
                    <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 20 20">
                      <path fillRule="evenodd" d="M3.707 2.293a1 1 0 00-1.414 1.414l14 14a1 1 0 001.414-1.414l-1.473-1.473A10.014 10.014 0 0019.542 10C18.268 5.943 14.478 3 10 3a9.958 9.958 0 00-4.512 1.074l-1.78-1.781zm4.261 4.26l1.514 1.515a2.003 2.003 0 012.45 2.45l1.514 1.514a4 4 0 00-5.478-5.478z" clipRule="evenodd" />
                      <path d="M15.171 13.576l1.414 1.414a1 1 0 00.707.293h.765l.264.264a1 1 0 11-1.414 1.414L15.171 15.99a10.070 10.070 0 01-4.171.828c-4.478 0-8.268-2.943-9.542-7a9.958 9.958 0 011.073-4.512l-.781-.78C2.506 6.282 1.566 8.07 1.034 10c1.274 4.057 5.064 7 9.542 7 1.775 0 3.504-.29 5.09-.827z" />
                    </svg>
                  )}
                </button>
              </div>
            </div>

            {/* Error Message */}
            {error && (
              <div className="p-3 bg-red-50 border border-red-200 rounded-lg">
                <p className="text-sm text-red-600">{error}</p>
              </div>
            )}

            {/* Login Button */}
            <button
              type="submit"
              className="w-full bg-indigo-600 hover:bg-indigo-700 text-white font-semibold py-2.5 rounded-lg transition duration-200 mt-6"
            >
              Sign In
            </button>
          </form>

          {/* Demo Button */}
          <button
            type="button"
            onClick={handleDemoFill}
            className="w-full mt-3 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold py-2.5 rounded-lg transition duration-200"
          >
            Fill Demo Credentials
          </button>
        </div>

        {/* Notes Section */}
        <div className="mt-6 bg-white rounded-lg shadow-md p-6 border-l-4 border-blue-500">
          <h2 className="text-lg font-semibold text-slate-900 mb-3 flex items-center">
            <svg className="w-5 h-5 text-blue-500 mr-2" fill="currentColor" viewBox="0 0 20 20">
              <path d="M2 5a2 2 0 012-2h12a2 2 0 012 2v10a2 2 0 01-2 2H4a2 2 0 01-2-2V5z" />
            </svg>
            Demo Account Credentials
          </h2>
          
          <div className="space-y-3">
            <div className="bg-slate-50 rounded p-3">
              <p className="text-xs text-slate-500 uppercase tracking-wide font-semibold">Email</p>
              <div className="flex items-center justify-between mt-1">
                <code className="text-sm font-mono text-slate-900 break-all">{DUMMY_EMAIL}</code>
                <button
                  onClick={() => {
                    navigator.clipboard.writeText(DUMMY_EMAIL)
                  }}
                  className="ml-2 p-1 hover:bg-slate-200 rounded text-xs text-slate-600"
                  title="Copy to clipboard"
                >
                  <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
                    <path d="M8 3a1 1 0 011-1h2a1 1 0 011 1v2h2V4a3 3 0 00-3-3H9a3 3 0 00-3 3v2h2V3z" />
                    <path d="M6 5a2 2 0 012-2h4a2 2 0 012 2v12a2 2 0 01-2 2H8a2 2 0 01-2-2V5z" />
                  </svg>
                </button>
              </div>
            </div>

            <div className="bg-slate-50 rounded p-3">
              <p className="text-xs text-slate-500 uppercase tracking-wide font-semibold">Password</p>
              <div className="flex items-center justify-between mt-1">
                <code className="text-sm font-mono text-slate-900">{DUMMY_PASSWORD}</code>
                <button
                  onClick={() => {
                    navigator.clipboard.writeText(DUMMY_PASSWORD)
                  }}
                  className="ml-2 p-1 hover:bg-slate-200 rounded text-xs text-slate-600"
                  title="Copy to clipboard"
                >
                  <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
                    <path d="M8 3a1 1 0 011-1h2a1 1 0 011 1v2h2V4a3 3 0 00-3-3H9a3 3 0 00-3 3v2h2V3z" />
                    <path d="M6 5a2 2 0 012-2h4a2 2 0 012 2v12a2 2 0 01-2 2H8a2 2 0 01-2-2V5z" />
                  </svg>
                </button>
              </div>
            </div>
          </div>

          <div className="mt-4 p-3 bg-blue-50 rounded border border-blue-200">
            <p className="text-xs text-blue-700">
              <span className="font-semibold">💡 Tip:</span> Click "Fill Demo Credentials" button above to auto-populate the login form.
            </p>
          </div>
        </div>

        {/* Footer */}
        <div className="text-center mt-4">
          <p className="text-xs text-slate-500">
            This is a demo application for invoice processing automation
          </p>
        </div>
      </div>
    </div>
  )
}
