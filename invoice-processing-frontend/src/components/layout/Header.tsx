import React, { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileText, Menu, X, LogOut, User } from 'lucide-react'
import { useAuth } from '@hooks/useAuth'

interface HeaderProps {
  sidebarOpen: boolean
  setSidebarOpen: (open: boolean) => void
}

export const Header: React.FC<HeaderProps> = ({ sidebarOpen, setSidebarOpen }) => {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [userMenuOpen, setUserMenuOpen] = useState(false)

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  return (
    <header className="bg-white border-b border-slate-200 sticky top-0 z-30">
      <div className="container-main flex items-center justify-between h-16">
        {/* Logo and Brand */}
        <Link
          to="/"
          className="flex items-center gap-2 font-bold text-xl text-slate-900 hover:text-blue-600 transition-colors"
        >
          <div className="bg-blue-600 text-white p-2 rounded-lg">
            <FileText size={20} />
          </div>
          <span>Invoice Pro</span>
        </Link>

        {/* Desktop Navigation */}
        <nav className="hidden md:flex items-center gap-6">
          <Link
            to="/dashboard"
            className="text-slate-700 hover:text-blue-600 transition-colors"
          >
            Dashboard
          </Link>
          <Link
            to="/upload"
            className="text-slate-700 hover:text-blue-600 transition-colors"
          >
            Upload
          </Link>
          <Link
            to="/invoices"
            className="text-slate-700 hover:text-blue-600 transition-colors"
          >
            Invoices
          </Link>
        </nav>

        {/* Right Section - User Menu and Mobile Toggle */}
        <div className="flex items-center gap-4">
          {/* User Menu - Desktop */}
          <div className="hidden md:block relative">
            <button
              onClick={() => setUserMenuOpen(!userMenuOpen)}
              className="flex items-center gap-2 px-3 py-2 hover:bg-slate-100 rounded-lg transition-colors"
            >
              <User size={20} className="text-slate-600" />
              <span className="text-sm text-slate-700 font-medium truncate max-w-xs">
                {user?.email || 'User'}
              </span>
            </button>

            {/* Dropdown Menu */}
            {userMenuOpen && (
              <div className="absolute right-0 mt-2 w-48 bg-white rounded-lg shadow-lg border border-slate-200 py-2">
                <div className="px-4 py-2 border-b border-slate-100">
                  <p className="text-xs text-slate-500 uppercase tracking-wide">Logged in as</p>
                  <p className="text-sm font-medium text-slate-900 break-all">{user?.email}</p>
                </div>
                <button
                  onClick={handleLogout}
                  className="w-full text-left px-4 py-2 text-sm text-slate-700 hover:bg-slate-100 flex items-center gap-2 transition-colors"
                >
                  <LogOut size={16} />
                  Logout
                </button>
              </div>
            )}
          </div>

          {/* Mobile Menu Toggle */}
          <button
            onClick={() => setSidebarOpen(!sidebarOpen)}
            className="md:hidden p-2 hover:bg-slate-100 rounded-lg transition-colors"
          >
            {sidebarOpen ? (
              <X size={24} className="text-slate-700" />
            ) : (
              <Menu size={24} className="text-slate-700" />
            )}
          </button>
        </div>
      </div>
    </header>
  )
}
