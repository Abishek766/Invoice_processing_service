import React from 'react'
import { Link, useLocation } from 'react-router-dom'
import { clsx } from 'clsx'
import {
  LayoutGrid,
  Upload,
  FileText,
  CheckSquare,
  Settings,
  HelpCircle,
} from 'lucide-react'

interface SidebarProps {
  isOpen: boolean
  onClose?: () => void
}

export const Sidebar: React.FC<SidebarProps> = ({ isOpen, onClose }) => {
  const location = useLocation()

  const links = [
    {
      icon: LayoutGrid,
      label: 'Dashboard',
      path: '/dashboard',
    },
    {
      icon: Upload,
      label: 'Upload Invoice',
      path: '/upload',
    },
    {
      icon: CheckSquare,
      label: 'Reviews',
      path: '/review',
    },
    {
      icon: FileText,
      label: 'All Invoices',
      path: '/invoices',
    },
    {
      icon: Settings,
      label: 'Settings',
      path: '/settings',
    },
    {
      icon: HelpCircle,
      label: 'Help',
      path: '/help',
    },
  ]

  const isActive = (path: string) => location.pathname === path

  const content = (
    <nav className="space-y-1 p-4">
      {links.map((link) => {
        const Icon = link.icon
        return (
          <Link
            key={link.path}
            to={link.path}
            onClick={onClose}
            className={clsx(
              'flex items-center gap-3 px-4 py-3 rounded-lg transition-colors',
              isActive(link.path)
                ? 'bg-blue-50 text-blue-600 font-medium'
                : 'text-slate-700 hover:bg-slate-100'
            )}
          >
            <Icon size={20} />
            <span>{link.label}</span>
          </Link>
        )
      })}
    </nav>
  )

  return (
    <>
      {/* Mobile Overlay */}
      {isOpen && (
        <div
          className="fixed inset-0 bg-black bg-opacity-50 md:hidden z-20"
          onClick={onClose}
        />
      )}

      {/* Sidebar */}
      <aside
        className={clsx(
          'fixed md:relative left-0 top-16 md:top-0 h-[calc(100vh-64px)] md:h-screen',
          'w-64 bg-white border-r border-slate-200',
          'transform transition-transform md:translate-x-0 z-20',
          isOpen ? 'translate-x-0' : '-translate-x-full'
        )}
      >
        <div className="overflow-y-auto">{content}</div>
      </aside>
    </>
  )
}
