import React, { useState, useEffect } from 'react'
// @ts-ignore
import { Card, CardHeader, CardBody, Button, Alert, Loader } from '@components/common'
import { CheckCircle, FileText } from 'lucide-react'
import { processingApi } from '@api/processingApi'
import { handleApiError } from '@utils/errorHandler'
// @ts-ignore
import type { RecentInvoice } from '@api/processingApi'

interface ReviewInvoice extends RecentInvoice {
  extracted_fields?: Record<string, any>
  deduction_response?: Record<string, any> | null
  review_reason?: string
  final_decision?: string
}

interface ReviewState {
  invoices: ReviewInvoice[]
  isLoading: boolean
  error: string | null
}

interface SubmittingReview {
  [key: string]: boolean
}

interface RejectFormState {
  [key: string]: { showForm: boolean; reason: string }
}

export const Review: React.FC = () => {
  const [reviewState, setReviewState] = useState<ReviewState>({
    invoices: [],
    isLoading: true,
    error: null,
  })
  const [submittingReviews, setSubmittingReviews] = useState<SubmittingReview>({})
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [rejectForms, setRejectForms] = useState<RejectFormState>({})

  // Fetch pending reviews on mount
  useEffect(() => {
    fetchPendingReviews()
  }, [])

  const fetchPendingReviews = async () => {
    setReviewState((prev) => ({ ...prev, isLoading: true, error: null }))
    try {
      const data = await processingApi.getDashboardData(100, 0)
      
      // Filter for pending_review status and fetch details for each
      const pendingReviews = data.recent_invoices.filter(inv => inv.status === 'pending_review')
      
      const reviewsWithDetails: ReviewInvoice[] = []
      for (const invoice of pendingReviews) {
        try {
          const details = await processingApi.getProcessingRequest(invoice.request_id)
          
          // Check review history to see if there's a final decision (approved/rejected)
          const reviewHistory = details.review_history || []
          const latestReview = reviewHistory.length > 0 ? reviewHistory[reviewHistory.length - 1] : null
          
          console.log(`[fetchPendingReviews] ${invoice.request_id}:`, {
            latestReview: latestReview ? { review_decision: latestReview.review_decision, review_sequence: latestReview.review_sequence_number } : null,
            invoiceStatus: invoice.status,
            allReviews: reviewHistory.map(r => ({ decision: r.review_decision, sequence: r.review_sequence_number }))
          })
          
          // If the latest review is not "pending", skip this invoice (it's been decided)
          if (latestReview && latestReview.review_decision !== 'pending') {
            console.log(`[Review] Skipping ${invoice.request_id} - already has decision: ${latestReview.review_decision}`)
            continue
          }
          
          reviewsWithDetails.push({
            ...invoice,
            extracted_fields: details.extracted_fields || undefined,
            deduction_response: details.deduction_response || null,
            review_reason: (details as any).review_reason,
            final_decision: (details as any).decision,
          })
        } catch (err) {
          console.error(`Failed to fetch details for ${invoice.request_id}:`, err)
          reviewsWithDetails.push(invoice)
        }
      }
      
      setReviewState((prev) => ({
        ...prev,
        invoices: reviewsWithDetails,
        isLoading: false,
      }))
    } catch (error) {
      const apiError = await handleApiError(error)
      setReviewState((prev) => ({
        ...prev,
        error: apiError.message,
        isLoading: false,
      }))
    }
  }

  const handleApprove = async (requestId: string) => {
    setSubmittingReviews((prev) => ({ ...prev, [requestId]: true }))
    setSubmitError(null)

    try {
      // Find the invoice to get its processing_stage
      const invoice = reviewState.invoices.find(inv => inv.request_id === requestId)
      if (!invoice) {
        setSubmitError('Invoice not found')
        setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
        return
      }

      // Fetch full details to get the processing_stage
      const details = await processingApi.getProcessingRequest(requestId)
      const processingStage = details.processing_stage || 'approval_layer'

      console.log('[handleApprove] Submitting:', { requestId, processingStage, decision: 'approved' })

      const response = await processingApi.submitReviewDecision(
        requestId,
        processingStage,
        'approved'
      )

      console.log('[handleApprove] Response:', { status: response.status, ok: response.ok })

      if (!response.ok) {
        const error = await handleApiError(response)
        setSubmitError(error.message)
        setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
        return
      }

      // Refresh the list after a short delay
      setTimeout(() => {
        fetchPendingReviews()
        setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
      }, 2000)
    } catch (error) {
      const apiError = await handleApiError(error)
      setSubmitError(apiError.message)
      setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
    }
  }

  const handleRejectClick = (requestId: string) => {
    setRejectForms((prev) => ({
      ...prev,
      [requestId]: { showForm: true, reason: prev[requestId]?.reason || '' }
    }))
  }

  const handleRejectCancel = (requestId: string) => {
    setRejectForms((prev) => ({
      ...prev,
      [requestId]: { showForm: false, reason: '' }
    }))
  }

  const handleRejectSubmit = async (requestId: string) => {
    const reason = rejectForms[requestId]?.reason?.trim()
    
    if (!reason) {
      setSubmitError('Rejection reason is required')
      return
    }

    setSubmittingReviews((prev) => ({ ...prev, [requestId]: true }))
    setSubmitError(null)

    try {
      // Find the invoice to get its processing_stage
      const invoice = reviewState.invoices.find(inv => inv.request_id === requestId)
      if (!invoice) {
        setSubmitError('Invoice not found')
        setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
        return
      }

      // Fetch full details to get the processing_stage
      const details = await processingApi.getProcessingRequest(requestId)
      const processingStage = details.processing_stage || 'approval_layer'

      const response = await processingApi.submitReviewDecision(
        requestId,
        processingStage,
        'rejected',
        reason
      )

      if (!response.ok) {
        const error = await handleApiError(response)
        setSubmitError(error.message)
        setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
        return
      }

      // Refresh the list after a short delay
      setTimeout(() => {
        fetchPendingReviews()
        setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
        setRejectForms((prev) => ({
          ...prev,
          [requestId]: { showForm: false, reason: '' }
        }))
      }, 2000)
    } catch (error) {
      const apiError = await handleApiError(error)
      setSubmitError(apiError.message)
      setSubmittingReviews((prev) => ({ ...prev, [requestId]: false }))
    }
  }

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-slate-900">Pending Reviews</h1>
        <p className="text-slate-600 mt-1">Review invoices awaiting approval or rejection</p>
      </div>

      {submitError && (
        <Alert
          type="error"
          title="Submission Error"
          message={submitError}
          onClose={() => setSubmitError(null)}
        />
      )}

      {reviewState.isLoading ? (
        <Card>
          <CardBody>
            <Loader text="Loading pending reviews..." size="md" />
          </CardBody>
        </Card>
      ) : reviewState.error ? (
        <Alert
          type="error"
          title="Error Loading Reviews"
          message={reviewState.error}
          onClose={() => setReviewState((prev) => ({ ...prev, error: null }))}
        />
      ) : reviewState.invoices.length === 0 ? (
        <Card>
          <CardBody>
            <div className="text-center py-12">
              <CheckCircle size={64} className="mx-auto text-green-600 mb-4" />
              <h2 className="text-2xl font-bold text-slate-900">No Pending Reviews</h2>
              <p className="text-slate-600 mt-2">All invoices have been processed or are waiting for extraction.</p>
            </div>
          </CardBody>
        </Card>
      ) : (
        <div className="space-y-4">
          {reviewState.invoices.map((invoice) => (
            <Card key={invoice.request_id}>
              <CardBody>
                <div className="space-y-4">
                  {/* Header with document name and status */}
                  <div className="flex items-start justify-between pb-4 border-b border-slate-200">
                    <div className="flex items-start gap-3 flex-1">
                      <FileText size={24} className="text-blue-600 mt-1 flex-shrink-0" />
                      <div className="flex-1 min-w-0">
                        <p className="font-semibold text-slate-900">{invoice.document_name}</p>
                        <p className="text-sm text-slate-600 mt-1">Request ID: {invoice.request_id}</p>
                        {invoice.created_at && (
                          <p className="text-xs text-slate-500 mt-1">
                            {new Date(invoice.created_at).toLocaleString()}
                          </p>
                        )}
                      </div>
                    </div>
                    <span className="inline-block px-3 py-1 bg-amber-100 text-amber-800 text-xs font-semibold rounded flex-shrink-0 ml-4">
                      PENDING REVIEW
                    </span>
                  </div>

                  {/* Review Reason */}
                  {invoice.review_reason && (
                    <div className="p-3 bg-amber-50 rounded border border-amber-200">
                      <p className="text-xs font-semibold text-amber-900 uppercase mb-1">Review Reason</p>
                      <p className="text-sm text-amber-900">{invoice.review_reason}</p>
                    </div>
                  )}

                  {/* Extracted Fields */}
                  {invoice.extracted_fields && Object.keys(invoice.extracted_fields).length > 0 && (
                    <div>
                      <p className="text-sm font-semibold text-slate-900 mb-2">Extracted Invoice Data</p>
                      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                        {Object.entries(invoice.extracted_fields).map(([key, value]) => (
                          <div key={key} className="p-3 bg-slate-50 rounded border border-slate-200">
                            <p className="text-xs font-semibold text-slate-600 uppercase mb-1">
                              {key.replace(/_/g, ' ')}
                            </p>
                            <p className="text-sm text-slate-900 font-medium break-words">
                              {typeof value === 'object' ? JSON.stringify(value) : String(value)}
                            </p>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Deduction Findings */}
                  {invoice.deduction_response && (
                    <div>
                      <p className="text-sm font-semibold text-slate-900 mb-2">Deduction Service Findings</p>
                      <div className="p-3 bg-blue-50 rounded border border-blue-200">
                        {invoice.deduction_response.remarks && (
                          <div className="mb-3">
                            <p className="text-xs font-semibold text-blue-900 uppercase mb-1">Remarks</p>
                            <p className="text-sm text-blue-800">{invoice.deduction_response.remarks}</p>
                          </div>
                        )}

                        {invoice.deduction_response.detected_fields && (
                          <div>
                            <p className="text-xs font-semibold text-blue-900 uppercase mb-2">Detected Fields</p>
                            <div className="space-y-2">
                              {Object.entries(invoice.deduction_response.detected_fields).map(
                                ([field, fieldData]: [string, any]) => (
                                  <div key={field} className="text-sm text-blue-800 flex justify-between">
                                    <span className="font-medium">{field.replace(/_/g, ' ')}:</span>
                                    <span>
                                      {fieldData.value && (
                                        <>
                                          {typeof fieldData.value === 'object'
                                            ? JSON.stringify(fieldData.value)
                                            : fieldData.value}
                                          {fieldData.confidence !== undefined && (
                                            <span className="text-blue-600 ml-2">
                                              ({(fieldData.confidence * 100).toFixed(0)}%)
                                            </span>
                                          )}
                                        </>
                                      )}
                                    </span>
                                  </div>
                                )
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Reject Form (shown when reject clicked) */}
                  {rejectForms[invoice.request_id]?.showForm && (
                    <div className="p-4 bg-red-50 rounded border border-red-200 space-y-3">
                      <p className="text-sm font-semibold text-red-900">Rejection Reason</p>
                      <textarea
                        value={rejectForms[invoice.request_id]?.reason || ''}
                        onChange={(e) =>
                          setRejectForms((prev) => ({
                            ...prev,
                            [invoice.request_id]: {
                              ...prev[invoice.request_id],
                              reason: e.target.value
                            }
                          }))
                        }
                        placeholder="Enter reason for rejection..."
                        className="w-full p-2 border border-red-300 rounded text-sm text-slate-900 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-red-500"
                        rows={3}
                      />
                      <div className="flex gap-2">
                        <Button
                          onClick={() => handleRejectSubmit(invoice.request_id)}
                          isLoading={submittingReviews[invoice.request_id]}
                          variant="danger"
                          className="flex-1"
                        >
                          {submittingReviews[invoice.request_id] ? 'Submitting...' : 'Confirm Rejection'}
                        </Button>
                        <Button
                          onClick={() => handleRejectCancel(invoice.request_id)}
                          variant="ghost"
                          className="flex-1"
                        >
                          Cancel
                        </Button>
                      </div>
                    </div>
                  )}

                  {/* Action Buttons */}
                  {!rejectForms[invoice.request_id]?.showForm && (
                    <div className="flex gap-3 pt-2 border-t border-slate-200">
                      <Button
                        onClick={() => handleApprove(invoice.request_id)}
                        isLoading={submittingReviews[invoice.request_id]}
                        className="flex-1"
                      >
                        {submittingReviews[invoice.request_id] ? 'Approving...' : 'Approve'}
                      </Button>
                      <Button
                        onClick={() => handleRejectClick(invoice.request_id)}
                        isLoading={submittingReviews[invoice.request_id]}
                        variant="danger"
                        className="flex-1"
                      >
                        {submittingReviews[invoice.request_id] ? 'Processing...' : 'Reject'}
                      </Button>
                    </div>
                  )}
                </div>
              </CardBody>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
