import React, { useState, useEffect } from 'react'
import { useParams } from 'react-router-dom'
import {
  Card,
  CardHeader,
  CardBody,
  CardFooter,
  Button,
  Badge,
  Loader,
  Alert,
} from '@components/common'
import { CheckCircle, AlertCircle, Eye, EyeOff } from 'lucide-react'
import { processingApi } from '@api/processingApi'
import { handleApiError } from '@utils/errorHandler'
// @ts-ignore
import { InvoiceData } from '@types';
import { formatCurrency, formatDate } from '@utils/formatters'

interface ValidationResult {
  stage: string
  status: 'pass' | 'fail' | 'warning'
  message: string
  details?: Record<string, any>
}

interface ProcessingDetailsState {
  invoice: InvoiceData | null
  validationResults: ValidationResult[]
  loading: boolean
  error: string | null
}

export const ProcessingDetails: React.FC = () => {
  const { id } = useParams<{ id: string }>()
  const [state, setState] = useState<ProcessingDetailsState>({
    invoice: null,
    validationResults: [],
    loading: true,
    error: null,
  })
  const [showRawData, setShowRawData] = useState(false)

  useEffect(() => {
    const loadDetails = async () => {
      if (!id) return

      try {
        setState((prev) => ({ ...prev, loading: true }))
        const data = await processingApi.getProcessingRequest(id)
        setState((prev) => ({
          ...prev,
          invoice: data as any,
          validationResults: [],
        }))
      } catch (error) {
        const apiError = await handleApiError(error)
        setState((prev) => ({
          ...prev,
          error: apiError.message,
        }))
      } finally {
        setState((prev) => ({ ...prev, loading: false }))
      }
    }

    loadDetails()
  }, [id])

  if (state.loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <Loader size="lg" text="Loading invoice details..." />
      </div>
    )
  }

  if (state.error || !state.invoice) {
    return (
      <div className="max-w-4xl mx-auto">
        <Alert
          type="error"
          title="Error"
          message={state.error || 'Invoice not found'}
        />
      </div>
    )
  }

  const { invoice } = state

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-3xl font-bold text-slate-900">Invoice Details</h1>
        <p className="text-slate-600 mt-1">Invoice #{invoice.invoice_number}</p>
      </div>

      {/* Invoice Summary */}
      <Card>
        <CardHeader
          title="Invoice Summary"
          action={
            <Badge
              status={invoice.status as any}
              className={invoice.status === 'approved' ? 'bg-green-100' : 'bg-yellow-100'}
            />
          }
        />
        <CardBody>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div>
              <p className="text-sm text-slate-600">Invoice Number</p>
              <p className="text-lg font-semibold text-slate-900">
                {invoice.invoice_number}
              </p>
            </div>
            <div>
              <p className="text-sm text-slate-600">Date</p>
              <p className="text-lg font-semibold text-slate-900">
                {formatDate(invoice.invoice_date)}
              </p>
            </div>
            <div>
              <p className="text-sm text-slate-600">Amount</p>
              <p className="text-lg font-semibold text-slate-900">
                {formatCurrency(invoice.total_amount)}
              </p>
            </div>
            <div>
              <p className="text-sm text-slate-600">Status</p>
              <p className="text-lg font-semibold text-slate-900">
                {invoice.status?.toUpperCase() || 'UNKNOWN'}
              </p>
            </div>
          </div>
        </CardBody>
      </Card>

      {/* Extracted Data */}
      <Card>
        <CardHeader
          title="Extracted Data"
          action={
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowRawData(!showRawData)}
            >
              {showRawData ? <EyeOff size={18} /> : <Eye size={18} />}
            </Button>
          }
        />
        <CardBody>
          {showRawData ? (
            <pre className="bg-slate-900 text-slate-100 p-4 rounded-lg overflow-auto text-xs">
              {JSON.stringify(invoice, null, 2)}
            </pre>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              {/* Vendor Info */}
              <div>
                <h4 className="font-semibold text-slate-900 mb-3">Vendor</h4>
                <div className="space-y-2">
                  <p>
                    <span className="text-slate-600">Name:</span>{' '}
                    <span className="font-medium">{invoice.vendor_name}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Tax ID:</span>{' '}
                    <span className="font-medium">{invoice.vendor_tax_id || 'N/A'}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Email:</span>{' '}
                    <span className="font-medium">{invoice.vendor_email || 'N/A'}</span>
                  </p>
                </div>
              </div>

              {/* Invoice Items */}
              <div>
                <h4 className="font-semibold text-slate-900 mb-3">Items ({invoice.items?.length || 0})</h4>
                <div className="space-y-2">
                  {invoice.items?.slice(0, 3).map((item: any, idx: number) => (
                    <div key={idx} className="text-sm">
                      <p className="font-medium text-slate-900">{item.description}</p>
                      <p className="text-slate-600">
                        {item.quantity} x {formatCurrency(item.unit_price)} = {formatCurrency(item.amount)}
                      </p>
                    </div>
                  ))}
                  {(invoice.items?.length || 0) > 3 && (
                    <p className="text-slate-600 text-sm">
                      +{(invoice.items?.length || 0) - 3} more items
                    </p>
                  )}
                </div>
              </div>
            </div>
          )}
        </CardBody>
      </Card>

      {/* Validation Results */}
      <Card>
        <CardHeader title="Validation Results" />
        <CardBody>
          <div className="space-y-3">
            {state.validationResults.map((result, idx) => (
              <div
                key={idx}
                className="flex items-start gap-3 p-3 rounded-lg border"
                style={{
                  backgroundColor:
                    result.status === 'pass'
                      ? 'rgba(16, 185, 129, 0.1)'
                      : result.status === 'warning'
                      ? 'rgba(245, 158, 11, 0.1)'
                      : 'rgba(239, 68, 68, 0.1)',
                  borderColor:
                    result.status === 'pass'
                      ? '#d1fae5'
                      : result.status === 'warning'
                      ? '#fef3c7'
                      : '#fee2e2',
                }}
              >
                {result.status === 'pass' ? (
                  <CheckCircle
                    size={20}
                    className="text-green-600 flex-shrink-0 mt-0.5"
                  />
                ) : (
                  <AlertCircle
                    size={20}
                    className={`flex-shrink-0 mt-0.5 ${
                      result.status === 'warning'
                        ? 'text-yellow-600'
                        : 'text-red-600'
                    }`}
                  />
                )}
                <div className="flex-1">
                  <p className="font-medium text-slate-900">{result.stage}</p>
                  <p className="text-sm text-slate-600">{result.message}</p>
                  {result.details && (
                    <details className="mt-2">
                      <summary className="cursor-pointer text-sm text-slate-600 hover:text-slate-900">
                        View Details
                      </summary>
                      <pre className="mt-2 bg-slate-50 p-2 rounded text-xs overflow-auto">
                        {JSON.stringify(result.details, null, 2)}
                      </pre>
                    </details>
                  )}
                </div>
              </div>
            ))}
          </div>
        </CardBody>
      </Card>

      {/* Actions */}
      {invoice.status === 'pending_review' && (
        <Card>
          <CardFooter>
            <div className="flex gap-3">
              <Button variant="primary" className="flex-1">
                Approve Invoice
              </Button>
              <Button variant="danger" className="flex-1">
                Reject Invoice
              </Button>
            </div>
          </CardFooter>
        </Card>
      )}
    </div>
  )
}
