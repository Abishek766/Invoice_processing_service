import React, { useState, useEffect } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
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
import { CheckCircle, AlertCircle, Eye, EyeOff, ArrowLeft } from 'lucide-react'
import { processingApi } from '@api/processingApi'
import { handleApiError } from '@utils/errorHandler'
// @ts-ignore
import type { ProcessingRequest } from '@types'
import { formatCurrency, formatDate } from '@utils/formatters'

export const InvoiceDetail: React.FC = () => {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [invoice, setInvoice] = useState<ProcessingRequest | null>(null)
  const [showRawData, setShowRawData] = useState(false)
  const [submittingReview, setSubmittingReview] = useState(false)

  useEffect(() => {
    const loadInvoiceDetails = async () => {
      if (!id) return

      try {
        setLoading(true)
        setError(null)
        const data = await processingApi.getProcessingRequest(id)
        setInvoice(data)
      } catch (err) {
        const error = await handleApiError(err)
        setError(error.message)
      } finally {
        setLoading(false)
      }
    }

    loadInvoiceDetails()
  }, [id])

  const handleApprove = async () => {
    if (!invoice) return
    try {
      setSubmittingReview(true)
      await processingApi.submitReviewDecision(
        invoice.request_id,
        invoice.processing_stage || 'approval_layer',
        'approved'
      )
      // Reload the data
      const updated = await processingApi.getProcessingRequest(id!)
      setInvoice(updated)
    } catch (err) {
      const error = await handleApiError(err)
      setError(error.message)
    } finally {
      setSubmittingReview(false)
    }
  }

  const handleReject = async () => {
    if (!invoice) return
    try {
      setSubmittingReview(true)
      await processingApi.submitReviewDecision(
        invoice.request_id,
        invoice.processing_stage || 'approval_layer',
        'rejected'
      )
      // Reload the data
      const updated = await processingApi.getProcessingRequest(id!)
      setInvoice(updated)
    } catch (err) {
      const error = await handleApiError(err)
      setError(error.message)
    } finally {
      setSubmittingReview(false)
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <Loader size="lg" text="Loading invoice details..." />
      </div>
    )
  }

  if (error || !invoice) {
    return (
      <div className="max-w-4xl mx-auto space-y-4">
        <button
          onClick={() => navigate('/dashboard')}
          className="flex items-center gap-2 text-blue-600 hover:text-blue-700 mb-4"
        >
          <ArrowLeft size={18} />
          Back to Dashboard
        </button>
        <Alert
          type="error"
          title="Error"
          message={error || 'Invoice not found'}
        />
      </div>
    )
  }

  const extractedFields = invoice.extracted_fields || {}
  const stages = invoice.stages || []

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {/* Header with Back Button */}
      <div className="flex items-start justify-between">
        <div className="flex-1">
          <div className="flex items-center gap-3 mb-2">
            <button
              onClick={() => navigate('/dashboard')}
              className="flex items-center gap-2 text-blue-600 hover:text-blue-700"
            >
              <ArrowLeft size={20} />
              Back
            </button>
          </div>
          <h1 className="text-3xl font-bold text-slate-900">Invoice Details</h1>
          <p className="text-slate-600 mt-1">Request ID: {invoice.request_id}</p>
        </div>
        <Badge
          status={invoice.status as any}
          className={
            invoice.status === 'approved'
              ? 'bg-green-100 text-green-800'
              : invoice.status === 'pending_review'
              ? 'bg-yellow-100 text-yellow-800'
              : invoice.status === 'rejected'
              ? 'bg-red-100 text-red-800'
              : 'bg-blue-100 text-blue-800'
          }
        />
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

      {/* Request Summary */}
      <Card>
        <CardHeader title="Request Summary" />
        <CardBody>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div>
              <p className="text-sm text-slate-600">Request ID</p>
              <p className="text-lg font-semibold text-slate-900 font-mono">{invoice.request_id}</p>
            </div>
            <div>
              <p className="text-sm text-slate-600">Status</p>
              <p className="text-lg font-semibold text-slate-900">{invoice.status?.toUpperCase()}</p>
            </div>
            <div>
              <p className="text-sm text-slate-600">Processing Stage</p>
              <p className="text-lg font-semibold text-slate-900">{invoice.processing_stage || 'N/A'}</p>
            </div>
            <div>
              <p className="text-sm text-slate-600">Created At</p>
              <p className="text-lg font-semibold text-slate-900">{formatDate(invoice.created_at)}</p>
            </div>
          </div>
        </CardBody>
      </Card>

      {/* Extracted Fields */}
      <Card>
        <CardHeader
          title="Extracted Fields"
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
            <pre className="bg-slate-900 text-slate-100 p-4 rounded-lg overflow-auto text-xs max-h-96">
              {JSON.stringify(extractedFields, null, 2)}
            </pre>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              {/* Vendor Info */}
              <div>
                <h4 className="font-semibold text-slate-900 mb-3">Vendor Information</h4>
                <div className="space-y-2 text-sm">
                  <p>
                    <span className="text-slate-600">Name:</span>{' '}
                    <span className="font-medium">{extractedFields.vendor_name || 'N/A'}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Email:</span>{' '}
                    <span className="font-medium">{extractedFields.vendor_email || 'N/A'}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">GST/Tax ID:</span>{' '}
                    <span className="font-medium">{extractedFields.gst_number || 'N/A'}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Contact:</span>{' '}
                    <span className="font-medium">{extractedFields.vendor_contact || 'N/A'}</span>
                  </p>
                </div>
              </div>

              {/* Invoice Info */}
              <div>
                <h4 className="font-semibold text-slate-900 mb-3">Invoice Information</h4>
                <div className="space-y-2 text-sm">
                  <p>
                    <span className="text-slate-600">Invoice Number:</span>{' '}
                    <span className="font-medium">{extractedFields.invoice_number || 'N/A'}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Invoice Date:</span>{' '}
                    <span className="font-medium">{extractedFields.invoice_date || 'N/A'}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Due Date:</span>{' '}
                    <span className="font-medium">{extractedFields.due_date || 'N/A'}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">PO Number:</span>{' '}
                    <span className="font-medium">{extractedFields.po_number || 'N/A'}</span>
                  </p>
                </div>
              </div>

              {/* Financial Summary */}
              <div>
                <h4 className="font-semibold text-slate-900 mb-3">Financial Summary</h4>
                <div className="space-y-2 text-sm">
                  <p>
                    <span className="text-slate-600">Subtotal:</span>{' '}
                    <span className="font-medium">{formatCurrency(extractedFields.subtotal)}</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Tax Rate:</span>{' '}
                    <span className="font-medium">{extractedFields.tax_rate || 0}%</span>
                  </p>
                  <p>
                    <span className="text-slate-600">Tax Amount:</span>{' '}
                    <span className="font-medium">{formatCurrency(extractedFields.tax_amount)}</span>
                  </p>
                  <p>
                    <span className="text-slate-600 font-semibold">Total Amount:</span>{' '}
                    <span className="font-bold text-lg">{formatCurrency(extractedFields.total_amount)}</span>
                  </p>
                </div>
              </div>

              {/* Items */}
              {extractedFields.items && extractedFields.items.length > 0 && (
                <div>
                  <h4 className="font-semibold text-slate-900 mb-3">
                    Items ({extractedFields.items.length})
                  </h4>
                  <div className="space-y-2 text-sm max-h-48 overflow-y-auto">
                    {extractedFields.items.map((item: any, idx: number) => (
                      <div key={idx} className="p-2 bg-slate-50 rounded">
                        <p className="font-medium text-slate-900">{item.description}</p>
                        <p className="text-slate-600">
                          Qty: {item.quantity} × {formatCurrency(item.unit_price)} = {formatCurrency(item.amount)}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </CardBody>
      </Card>

      {/* Processing Stages Timeline */}
      {stages.length > 0 && (
        <Card>
          <CardHeader title="Processing Stages" />
          <CardBody>
            <div className="space-y-3">
              {stages.map((stage: any, idx: number) => (
                <div
                  key={idx}
                  className="flex gap-4 p-4 rounded-lg border border-slate-200 hover:bg-slate-50 transition-colors"
                >
                  {/* Status Icon */}
                  <div className="flex-shrink-0 pt-1">
                    {stage.status === 'completed' ? (
                      <div className="w-8 h-8 bg-green-100 rounded-full flex items-center justify-center">
                        <CheckCircle size={18} className="text-green-600" />
                      </div>
                    ) : stage.status === 'failed' ? (
                      <div className="w-8 h-8 bg-red-100 rounded-full flex items-center justify-center">
                        <AlertCircle size={18} className="text-red-600" />
                      </div>
                    ) : stage.status === 'skipped' ? (
                      <div className="w-8 h-8 bg-gray-100 rounded-full flex items-center justify-center">
                        <span className="text-xs font-bold text-gray-600">-</span>
                      </div>
                    ) : (
                      <div className="w-8 h-8 bg-blue-100 rounded-full flex items-center justify-center">
                        <span className="text-xs font-bold text-blue-600">◄</span>
                      </div>
                    )}
                  </div>

                  {/* Stage Info */}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-start justify-between">
                      <div>
                        <p className="font-semibold text-slate-900 capitalize">
                          {stage.stage_name?.replace(/_/g, ' ')}
                        </p>
                        {stage.message && (
                          <p className="text-sm text-slate-600 mt-1">{stage.message}</p>
                        )}
                      </div>
                      <span
                        className={`text-xs font-medium px-2 py-1 rounded whitespace-nowrap ml-2 ${
                          stage.status === 'completed'
                            ? 'bg-green-100 text-green-800'
                            : stage.status === 'failed'
                            ? 'bg-red-100 text-red-800'
                            : stage.status === 'skipped'
                            ? 'bg-gray-100 text-gray-800'
                            : 'bg-blue-100 text-blue-800'
                        }`}
                      >
                        {stage.status?.toUpperCase()}
                      </span>
                    </div>

                    {/* Duration & Error Info */}
                    <div className="flex gap-4 mt-2 text-xs text-slate-500">
                      {stage.started_at && (
                        <span>Started: {new Date(stage.started_at).toLocaleTimeString()}</span>
                      )}
                      {stage.duration_seconds && (
                        <span>Duration: {stage.duration_seconds.toFixed(3)}s</span>
                      )}
                    </div>

                    {/* Error Details */}
                    {stage.error_message && (
                      <div className="mt-2 p-2 bg-red-50 rounded border border-red-200">
                        <p className="text-xs font-medium text-red-900">Error:</p>
                        <p className="text-xs text-red-800">{stage.error_message}</p>
                      </div>
                    )}
                  </div>

                  {/* Attempt Number */}
                  {stage.attempt_number && stage.attempt_number > 1 && (
                    <div className="flex-shrink-0 text-right">
                      <p className="text-xs font-medium text-slate-600">
                        Attempt {stage.attempt_number}
                      </p>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </CardBody>
        </Card>
      )}

      {/* Review History */}
      {invoice.review_history && invoice.review_history.length > 0 && (
        <Card>
          <CardHeader title="Review History" />
          <CardBody>
            <div className="space-y-3">
              {invoice.review_history.map((review: any, idx: number) => (
                <div
                  key={idx}
                  className="p-4 rounded-lg border border-slate-200 bg-slate-50"
                >
                  <div className="flex items-start justify-between">
                    <div>
                      <p className="font-semibold text-slate-900 capitalize">
                        {review.review_decision}
                      </p>
                      {review.reason && (
                        <p className="text-sm text-slate-600 mt-1">Reason: {review.reason}</p>
                      )}
                    </div>
                    <span
                      className={`text-xs font-medium px-2 py-1 rounded ${
                        review.review_decision === 'approved'
                          ? 'bg-green-100 text-green-800'
                          : review.review_decision === 'rejected'
                          ? 'bg-red-100 text-red-800'
                          : 'bg-blue-100 text-blue-800'
                      }`}
                    >
                      {review.review_decision?.toUpperCase()}
                    </span>
                  </div>
                  {review.reviewed_at && (
                    <p className="text-xs text-slate-500 mt-2">
                      Reviewed: {new Date(review.reviewed_at).toLocaleString()}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </CardBody>
        </Card>
      )}

      {/* Rejection Reason */}
      {invoice.rejection_reason && (
        <Card>
          <CardHeader title="Rejection Details" />
          <CardBody>
            <p className="text-slate-900">{invoice.rejection_reason}</p>
          </CardBody>
        </Card>
      )}

      {/* Action Buttons */}
      {invoice.status === 'pending_review' && (
        <Card>
          <CardFooter>
            <div className="flex gap-3 w-full">
              <Button
                variant="primary"
                className="flex-1"
                onClick={handleApprove}
                disabled={submittingReview}
              >
                {submittingReview ? 'Approving...' : '✓ Approve Invoice'}
              </Button>
              <Button
                variant="danger"
                className="flex-1"
                onClick={handleReject}
                disabled={submittingReview}
              >
                {submittingReview ? 'Rejecting...' : '✕ Reject Invoice'}
              </Button>
            </div>
          </CardFooter>
        </Card>
      )}
    </div>
  )
}
