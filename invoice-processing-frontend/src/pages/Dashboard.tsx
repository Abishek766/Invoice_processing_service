import React, { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { Card, CardHeader, CardBody, Skeleton, Alert } from '@components/common'
import { TrendingUp, FileText, Clock, AlertCircle } from 'lucide-react'
import { processingApi } from '@api/processingApi'
import { handleApiError } from '@utils/errorHandler'

export const Dashboard: React.FC = () => {
  const navigate = useNavigate()
  const [stats, setStats] = useState({
    totalInvoices: 0,
    pendingReview: 0,
    successfullyProcessed: 0,
    failedProcessing: 0,
  })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [recentInvoices, setRecentInvoices] = useState<any[]>([])

  useEffect(() => {
    const loadDashboardData = async () => {
      try {
        setLoading(true)
        // Single unified API call: no request_id param → returns dashboard stats + recent invoices
        const response = await processingApi.getDashboardData(50, 0)
        
        // Map response fields to component state
        setStats({
          totalInvoices: response.stats.total_invoices,
          pendingReview: response.stats.pending_review_count,
          successfullyProcessed: response.stats.successfully_processed_count,
          failedProcessing: response.stats.failed_count,
        })
        setRecentInvoices(response.recent_invoices || [])
      } catch (err) {
        const error = await handleApiError(err)
        setError(error.message)
      } finally {
        setLoading(false)
      }
    }

    loadDashboardData()
  }, [])

  if (loading) {
    return (
      <div className="space-y-6">
        <h1 className="text-3xl font-bold text-slate-900">Dashboard</h1>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          {[...Array(4)].map((_, i) => (
            <Card key={i}>
              <CardBody>
                <Skeleton className="h-6 w-20 mb-2" />
                <Skeleton className="h-8 w-32" />
              </CardBody>
            </Card>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-8">
      {/* Header */}
      <div>
        <h1 className="text-3xl font-bold text-slate-900">Dashboard</h1>
        <p className="text-slate-600 mt-1">Welcome to Invoice Processing System</p>
      </div>

      {/* Error Alert */}
      {error && (
        <Alert
          type="error"
          title="Error"
          message={error}
          onClose={() => setError(null)}
        />
      )}

      {/* Stats Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          icon={FileText}
          label="Total Invoices"
          value={stats.totalInvoices}
          color="blue"
        />
        <StatCard
          icon={Clock}
          label="Pending Review"
          value={stats.pendingReview}
          color="yellow"
        />
        <StatCard
          icon={TrendingUp}
          label="Successfully Processed"
          value={stats.successfullyProcessed}
          color="green"
        />
        <StatCard
          icon={AlertCircle}
          label="Failed"
          value={stats.failedProcessing}
          color="red"
        />
      </div>

      {/* Recent Invoices */}
      <Card>
        <CardHeader
          title="Recent Invoices"
          subtitle="Latest uploaded invoices and their status"
        />
        <CardBody>
          {recentInvoices.length === 0 ? (
            <p className="text-slate-600 py-8 text-center">No invoices yet</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-slate-200">
                  <tr>
                    <th className="text-left py-3 px-4 font-semibold text-slate-900">
                      Document
                    </th>
                    <th className="text-left py-3 px-4 font-semibold text-slate-900">
                      Status
                    </th>
                    <th className="text-left py-3 px-4 font-semibold text-slate-900">
                      Uploaded
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {recentInvoices.map((invoice) => (
                    <tr
                      key={invoice.request_id}
                      onClick={() => navigate(`/invoices/${invoice.request_id}`)}
                      className="border-b border-slate-100 hover:bg-slate-50 transition-colors cursor-pointer"
                    >
                      <td className="py-3 px-4">{invoice.document_name}</td>
                      <td className="py-3 px-4">
                        <span
                          className={`inline-block px-2 py-1 text-xs font-medium rounded ${
                            invoice.status === 'approved'
                              ? 'bg-green-100 text-green-800'
                              : invoice.status === 'pending_review'
                              ? 'bg-yellow-100 text-yellow-800'
                              : invoice.status === 'processing'
                              ? 'bg-blue-100 text-blue-800'
                              : 'bg-red-100 text-red-800'
                          }`}
                        >
                          {invoice.status?.toUpperCase().replace('_', ' ') || 'UNKNOWN'}
                        </span>
                      </td>
                      <td className="py-3 px-4">
                        {new Date(invoice.created_at).toLocaleDateString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  )
}

interface StatCardProps {
  icon: React.ComponentType<any>
  label: string
  value: number
  color: 'blue' | 'yellow' | 'green' | 'red'
}

const StatCard: React.FC<StatCardProps> = ({ icon: Icon, label, value, color }) => {
  const colorClasses = {
    blue: 'bg-blue-50 text-blue-600',
    yellow: 'bg-yellow-50 text-yellow-600',
    green: 'bg-green-50 text-green-600',
    red: 'bg-red-50 text-red-600',
  }

  return (
    <Card>
      <CardBody>
        <div className="flex items-start justify-between">
          <div>
            <p className="text-slate-600 text-sm font-medium">{label}</p>
            <p className="text-3xl font-bold text-slate-900 mt-2">{value}</p>
          </div>
          <div className={`p-3 rounded-lg ${colorClasses[color]}`}>
            <Icon size={24} />
          </div>
        </div>
      </CardBody>
    </Card>
  )
}
