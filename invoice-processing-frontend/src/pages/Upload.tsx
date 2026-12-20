import React, { useState, useRef, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
// @ts-ignore
import { Card, CardHeader, CardBody, Button, Alert, Loader } from '@components/common'
import { Upload as UploadIcon, FileText, CheckCircle, AlertCircle, Zap, Clock } from 'lucide-react'
import { useSSE } from '@hooks/useSSE'
import { handleApiError } from '@utils/errorHandler'
import { API_BASE_URL } from '@utils/constants'
// @ts-ignore
import type { ProcessingStage } from '@types'

interface Stage {
  name: string
  stage_name: string
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'review' | 'skipped'
  message: string | null
  error: string | null
}

interface ProcessingState {
  status: 'idle' | 'uploading' | 'processing' | 'complete' | 'error'
  stages: Map<string, Stage>
  error: string | null
  invoiceId: string | null
}

export const Upload: React.FC = () => {
  const navigate = useNavigate()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [processingState, setProcessingState] = useState<ProcessingState>({
    status: 'idle',
    stages: new Map(),
    error: null,
    invoiceId: null,
  })
  const [sseResponse, setSseResponse] = useState<Response | null>(null)
  const [finalDecision, setFinalDecision] = useState<'approved' | 'rejected' | 'human_review' | null>(null)
  const [sseError, setSseError] = useState<string | null>(null)
  const [failedStageName, setFailedStageName] = useState<string | null>(null)
  const [isRetrying, setIsRetrying] = useState(false)
  const [isServerError, setIsServerError] = useState(false)
  const [reviewCountdown, setReviewCountdown] = useState(10)

  // Load persisted state from localStorage on mount
  useEffect(() => {
    const persisted = localStorage.getItem('upload_session')
    if (persisted) {
      try {
        const data = JSON.parse(persisted)
        setProcessingState((prev) => ({
          ...prev,
          invoiceId: data.invoiceId,
          status: data.status,
          error: data.error,
        }))
        setFinalDecision(data.finalDecision)
        setFailedStageName(data.failedStageName)
        setIsServerError(data.isServerError)
        setSseError(data.sseError)
      } catch (err) {
        console.error('Failed to restore session:', err)
        localStorage.removeItem('upload_session')
      }
    }
  }, [])

  // Persist state to localStorage whenever it changes
  useEffect(() => {
    localStorage.setItem('upload_session', JSON.stringify({
      invoiceId: processingState.invoiceId,
      status: processingState.status,
      error: processingState.error,
      finalDecision,
      failedStageName,
      isServerError,
      sseError,
    }))
  }, [processingState.invoiceId, processingState.status, processingState.error, finalDecision, failedStageName, isServerError, sseError])

  // Memoize the callback
  const handleStageUpdate = useCallback((stage: ProcessingStage) => {
    console.log('[Upload] handleStageUpdate called:', stage.stage_name, stage.status);
    setProcessingState((prev) => {
      const newStages = new Map(prev.stages)
      const stageName = stage.stage_name || stage.name
      
      if (stage.status === 'failed') {
        setFailedStageName(stageName)
      }
      
      newStages.set(stageName, {
        name: stageName,
        stage_name: stageName,
        status: stage.status as 'pending' | 'processing' | 'completed' | 'failed' | 'review' | 'skipped',
        message: stage.message,
        error: stage.error_message || null,
      })
      
      console.log('[Upload] Processing state updated. Total stages:', newStages.size);
      return { ...prev, stages: newStages }
    })
  }, [])

  const result = useSSE(sseResponse, handleStageUpdate)

  useEffect(() => {
    setFinalDecision(result.finalDecision)
    setSseError(result.error)
    setIsServerError(result.isServerError)
    if (result.requestId) {
      setProcessingState((prev) => ({ ...prev, invoiceId: result.requestId }))
    }
  }, [result.finalDecision, result.error, result.isServerError, result.requestId])

  useEffect(() => {
    if (finalDecision === 'rejected') {
      setProcessingState((prev) => ({ ...prev, status: 'error' }))
    } else if (finalDecision === 'approved' || finalDecision === 'human_review') {
      setProcessingState((prev) => ({ ...prev, status: 'complete' }))
    }
  }, [finalDecision])

  // Countdown timer for human_review - after 10 seconds show "Pending" and go to Review page
  useEffect(() => {
    if (finalDecision === 'human_review' && reviewCountdown > 0) {
      const timer = setTimeout(() => {
        setReviewCountdown(reviewCountdown - 1)
      }, 1000)
      return () => clearTimeout(timer)
    }
  }, [finalDecision, reviewCountdown])

  useEffect(() => {
    if (sseError) {
      setProcessingState((prev) => ({ ...prev, status: 'error', error: sseError }))
    }
  }, [sseError])

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selectedFile = e.target.files?.[0]
    if (selectedFile) {
      const allowedTypes = ['application/pdf', 'image/jpeg', 'image/png', 'image/tiff']
      if (!allowedTypes.includes(selectedFile.type)) {
        setProcessingState((prev) => ({
          ...prev,
          status: 'error',
          error: 'Please upload a PDF or image file (JPEG, PNG, TIFF)',
        }))
        return
      }

      if (selectedFile.size > 10 * 1024 * 1024) {
        setProcessingState((prev) => ({
          ...prev,
          status: 'error',
          error: 'File size must be less than 10MB',
        }))
        return
      }

      setFile(selectedFile)
      setProcessingState((prev) => ({
        ...prev,
        status: 'idle',
        error: null,
        stages: new Map(),
      }))
      setFailedStageName(null)
    }
  }

  const handleUpload = async () => {
    if (!file) return

    try {
      setProcessingState((prev) => ({
        ...prev,
        status: 'uploading',
        error: null,
        stages: new Map(),
      }))
      setFailedStageName(null)
      setIsRetrying(false)

      // Create FormData with the file
      const formData = new FormData()
      formData.append('source_type', 'invoice_extraction')
      formData.append('invoice', file)

      console.log('[Upload] Sending POST request with FormData...')
      
      // Single POST request - validation happens on backend before streaming
      const response = await fetch(`${API_BASE_URL}/processing_invoice`, {
        method: 'POST',
        body: formData,
      })
      
      console.log('[Upload] Response status:', response.status)

      if (!response.ok) {
        // HTTP 400/500 - validation failed
        const error = await handleApiError(response)
        setProcessingState((prev) => ({
          ...prev,
          status: 'error',
          error: error.message,
        }))
        return
      }

      // HTTP 200 - SSE streaming is now active
      console.log('[Upload] HTTP 200 received. Streaming will start automatically...')
      setProcessingState((prev) => ({ ...prev, status: 'processing' }))
      setSseResponse(response)
    } catch (error) {
      const apiError = await handleApiError(error)
      setProcessingState((prev) => ({ ...prev, status: 'error', error: apiError.message }))
    }
  }

  const handleRetry = async () => {
    if (!processingState.invoiceId) {
      console.error('No invoiceId for retry')
      return
    }
    
    try {
      setIsRetrying(true)
      setProcessingState((prev) => ({ 
        ...prev, 
        status: 'processing', 
        error: null,
        stages: new Map(),
      }))
      setFailedStageName(null)
      
      // Create retry FormData with request_id
      const formData = new FormData()
      formData.append('source_type', 'retry')
      formData.append('request_id', processingState.invoiceId)

      console.log('[Upload] Retrying with request_id:', processingState.invoiceId)

      // Single request for retry
      const response = await fetch(`${API_BASE_URL}/processing_invoice`, {
        method: 'POST',
        body: formData,
      })

      if (!response.ok) {
        const error = await handleApiError(response)
        setProcessingState((prev) => ({ ...prev, error: error.message }))
        setIsRetrying(false)
        return
      }

      setSseResponse(response)
      setIsRetrying(false)
    } catch (error) {
      const apiError = await handleApiError(error)
      setProcessingState((prev) => ({
        ...prev,
        error: apiError.message,
      }))
      setIsRetrying(false)
    }
  }

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()
  }

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()
    const droppedFile = e.dataTransfer.files?.[0]
    if (droppedFile) {
      setFile(droppedFile)
      setProcessingState((prev) => ({
        ...prev,
        status: 'idle',
        error: null,
        stages: new Map(),
      }))
      setFailedStageName(null)
    }
  }

  const resetForm = () => {
    setFile(null)
    setProcessingState({ status: 'idle', stages: new Map(), error: null, invoiceId: null })
    setSseResponse(null)
    setFinalDecision(null)
    setSseError(null)
    setFailedStageName(null)
    setIsRetrying(false)
    setIsServerError(false)
    setReviewCountdown(10)
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-slate-900">New Invoice Processing</h1>
        <p className="text-slate-600 mt-1">Upload an invoice PDF or image for processing</p>
      </div>

      {processingState.error && (
        <Alert
          type="error"
          title="Upload Error"
          message={processingState.error}
          onClose={() => setProcessingState((prev) => ({ ...prev, error: null }))}
        />
      )}

      {processingState.status === 'idle' && (
        <Card>
          <CardHeader title="Upload invoice PDF" subtitle="Select an invoice document to process" />
          <CardBody>
            <div
              onDragOver={handleDragOver}
              onDrop={handleDrop}
              className="border-2 border-dashed border-slate-300 rounded-lg p-12 text-center hover:border-blue-500 hover:bg-blue-50 transition-colors cursor-pointer"
              onClick={() => fileInputRef.current?.click()}
            >
              <input
                ref={fileInputRef}
                type="file"
                onChange={handleFileChange}
                accept=".pdf,.jpg,.jpeg,.png,.tiff"
                className="hidden"
              />
              <UploadIcon size={48} className="mx-auto text-slate-400 mb-4" />
              <h3 className="text-lg font-semibold text-slate-900">Drag and drop or click to upload</h3>
              <p className="text-slate-600 mt-2">PDF or Image (JPEG, PNG, TIFF)</p>
            </div>

            {file && (
              <div className="mt-6 flex items-center justify-between p-4 bg-slate-50 rounded-lg border border-slate-200">
                <div className="flex items-center gap-3">
                  <FileText size={24} className="text-blue-600" />
                  <div>
                    <p className="font-medium text-slate-900">{file.name}</p>
                    <p className="text-sm text-slate-600">{(file.size / 1024 / 1024).toFixed(2)} MB</p>
                  </div>
                </div>
                <Button
                  variant="ghost"
                  onClick={() => {
                    setFile(null)
                    setProcessingState((prev) => ({ ...prev, status: 'idle' }))
                  }}
                >
                  Remove
                </Button>
              </div>
            )}

            {file && processingState.status === 'idle' && (
              <div className="mt-6 flex gap-3">
                <Button onClick={handleUpload} className="flex-1">
                  Upload and Process
                </Button>
              </div>
            )}
          </CardBody>
        </Card>
      )}

      {(processingState.status === 'uploading' || processingState.status === 'processing' || 
        processingState.status === 'complete' || (processingState.status === 'error' && processingState.stages.size > 0)) && (
        <Card>
          <CardHeader title="Processing Stages" subtitle="Your invoice is being processed through validation stages" />
          <CardBody>
            <div className="space-y-4">
              {/* Group stages by category */}
              {processingState.stages.size > 0 && (() => {
                const allStages = Array.from(processingState.stages.values())
                
                // Define the correct order of stages (matching backend execution order)
                const stageOrder = [
                  'input_validation',
                  'preprocessing',
                  'extraction',
                  'confidence_score_check',
                  'extraction_coverage_check',
                  'required_fields_check',
                  'deduction_service_call',
                  // Deduction internal stages (deduction_*) will appear here
                  'approval_layer',
                  'vendor_validation',
                  'invoice_validation',
                  'item_validation',
                  'total_amount_validation',
                  'tax_validation',
                  'final_approval',
                  'po_update',
                  'decision',
                ]
                
                // Separate deduction stages
                const mainStages = allStages
                  .filter(s => !s.stage_name.startsWith('deduction_') || s.stage_name === 'deduction_service_call')
                  .sort((a, b) => {
                    const indexA = stageOrder.indexOf(a.stage_name)
                    const indexB = stageOrder.indexOf(b.stage_name)
                    return (indexA === -1 ? 999 : indexA) - (indexB === -1 ? 999 : indexB)
                  })
                
                const deductionStages = allStages
                  .filter(s => s.stage_name.startsWith('deduction_') && s.stage_name !== 'deduction_service_call')
                  .sort((a, b) => a.stage_name.localeCompare(b.stage_name))

                console.log('[Upload] allStages:', allStages.map(s => s.stage_name));
                console.log('[Upload] mainStages:', mainStages.map(s => s.stage_name));
                console.log('[Upload] deductionStages:', deductionStages.map(s => s.stage_name));
                console.log('[Upload] deductionStages.length:', deductionStages.length);
                console.log('[Upload] Full deductionStages:', deductionStages);
                
                // Check if approval layer is complete (all its sub-stages are complete)
                const approvalSubStages = mainStages.filter(s => 
                  ['vendor_validation', 'invoice_validation', 'item_validation', 'total_amount_validation', 'tax_validation', 'final_approval', 'po_update'].includes(s.stage_name)
                )
                const approvalLayerStage = mainStages.find(s => s.stage_name === 'approval_layer')
                if (approvalLayerStage && approvalSubStages.length > 0) {
                  const allApprovalSubComplete = approvalSubStages.every(s => s.status === 'completed' || s.status === 'skipped')
                  if (allApprovalSubComplete && approvalLayerStage.status !== 'completed') {
                    approvalLayerStage.status = 'completed'
                  }
                }
                
                return (
                  <div className="space-y-2">
                    {mainStages.map((stage) => {
                      const isFailed = stage.status === 'failed'
                      const isAfterFailure = failedStageName && 
                        mainStages.map(s => s.stage_name).indexOf(failedStageName) <
                        mainStages.map(s => s.stage_name).indexOf(stage.stage_name)
                      
                      if (isAfterFailure) return null
                      
                      return (
                        <div key={stage.stage_name}>
                          {/* Main stage */}
                          <div
                            className={`p-4 rounded-lg border ${
                              isFailed 
                                ? 'border-red-200 bg-red-50'
                                : stage.status === 'completed'
                                ? 'border-green-200 bg-green-50'
                                : stage.status === 'skipped'
                                ? 'border-slate-200 bg-slate-50 opacity-75'
                                : 'border-slate-200 bg-slate-50'
                            }`}
                          >
                            <div className="flex items-start justify-between">
                              <div className="flex items-start gap-3 flex-1">
                                <div className="flex-shrink-0 mt-1">
                                  {stage.status === 'completed' && <CheckCircle size={20} className="text-green-600" />}
                                  {stage.status === 'processing' && <Zap size={20} className="text-blue-600 animate-spin" />}
                                  {stage.status === 'failed' && <AlertCircle size={20} className="text-red-600" />}
                                  {stage.status === 'review' && <AlertCircle size={20} className="text-amber-600" />}
                                  {stage.status === 'skipped' && <Clock size={20} className="text-slate-600" />}
                                </div>

                                <div className="flex-1 min-w-0">
                                  <p className="font-semibold text-slate-900 capitalize">
                                    {stage.stage_name.replace(/_/g, ' ')}
                                  </p>
                                  {stage.message && <p className="text-sm text-slate-600 mt-1">{stage.message}</p>}
                                  {isFailed && stage.error && (
                                    <div className="mt-2 p-3 bg-red-100 border border-red-300 rounded">
                                      <p className="text-sm font-medium text-red-800">Error:</p>
                                      <p className="text-sm text-red-700">{stage.error}</p>
                                    </div>
                                  )}
                                </div>
                              </div>

                              <div className="flex-shrink-0 ml-4">
                                {stage.status === 'completed' && (
                                  <span className="inline-block px-3 py-1 bg-green-200 text-green-800 text-xs font-semibold rounded">
                                    COMPLETED
                                  </span>
                                )}
                                {stage.status === 'processing' && (
                                  <span className="inline-block px-3 py-1 bg-blue-200 text-blue-800 text-xs font-semibold rounded">
                                    PROCESSING
                                  </span>
                                )}
                                {stage.status === 'skipped' && (
                                  <span className="inline-block px-3 py-1 bg-slate-200 text-slate-800 text-xs font-semibold rounded">
                                    SKIPPED
                                  </span>
                                )}
                                {stage.status === 'review' && (
                                  <span className="inline-block px-3 py-1 bg-amber-200 text-amber-800 text-xs font-semibold rounded">
                                    REVIEW
                                  </span>
                                )}
                                {isFailed && (
                                  <Button
                                    variant="danger"
                                    size="sm"
                                    onClick={handleRetry}
                                    isLoading={isRetrying}
                                  >
                                    {isRetrying ? 'Retrying...' : 'Retry'}
                                  </Button>
                                )}
                              </div>
                            </div>
                          </div>

                          {/* Deduction Service Sub-stages Card - Show right after deduction_service_call */}
                          {stage.stage_name === 'deduction_service_call' && (
                            <div className="mt-3 ml-4 p-4 border-2 border-blue-300 bg-blue-50 rounded-lg">
                              <div className="flex items-center gap-2 mb-3">
                                <Zap size={18} className="text-blue-600" />
                                <h3 className="font-semibold text-slate-900 text-sm">Deduction Service Tools</h3>
                              </div>
                              {deductionStages.length > 0 ? (
                                <div className="space-y-2">
                                  {deductionStages.map((substage) => (
                                    <div
                                      key={substage.stage_name}
                                      className="p-3 rounded border border-blue-200 bg-white"
                                    >
                                      <div className="flex items-start justify-between">
                                        <div className="flex items-start gap-2 flex-1">
                                          <div className="flex-shrink-0 mt-0.5">
                                            {substage.status === 'completed' && <CheckCircle size={16} className="text-green-600" />}
                                            {substage.status === 'processing' && <Zap size={16} className="text-blue-600 animate-spin" />}
                                          </div>
                                          <div className="flex-1 min-w-0">
                                            <p className="text-sm font-medium text-slate-900 capitalize">
                                              {substage.stage_name.replace('deduction_', '').replace(/_/g, ' ')}
                                            </p>
                                            {substage.message && <p className="text-xs text-slate-600 mt-0.5">{substage.message}</p>}
                                          </div>
                                        </div>
                                        <div className="flex-shrink-0 ml-2">
                                          {substage.status === 'completed' && (
                                            <span className="inline-block px-2 py-0.5 bg-green-200 text-green-800 text-xs font-semibold rounded">
                                              ✓
                                            </span>
                                          )}
                                          {substage.status === 'processing' && (
                                            <span className="inline-block px-2 py-0.5 bg-blue-200 text-blue-800 text-xs font-semibold rounded">
                                              ⟳
                                            </span>
                                          )}
                                        </div>
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              ) : (
                                <div className="p-3 rounded border border-blue-200 bg-white">
                                  <div className="flex items-center gap-2">
                                    <Clock size={16} className="text-slate-600" />
                                    <p className="text-sm text-slate-600">
                                      Skipped - all required fields are present
                                    </p>
                                  </div>
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )
              })()}

              {processingState.stages.size === 0 && <Loader text="Initializing processing..." size="md" />}
            </div>

            {/* Server Error Message */}
            {isServerError && sseError && (
              <div className="mt-6 p-4 rounded-lg border border-red-200 bg-red-50">
                <div className="flex items-start justify-between">
                  <div className="flex items-start gap-3 flex-1">
                    <AlertCircle size={20} className="text-red-600 mt-1 flex-shrink-0" />
                    <div className="flex-1">
                      <p className="font-semibold text-slate-900">Processing Error</p>
                      <p className="text-sm text-slate-600 mt-1">{sseError}</p>
                    </div>
                  </div>
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={handleRetry}
                    isLoading={isRetrying}
                    className="ml-4 flex-shrink-0"
                  >
                    {isRetrying ? 'Retrying...' : 'Retry'}
                  </Button>
                </div>
              </div>
            )}
          </CardBody>
        </Card>
      )}

      {processingState.status === 'complete' && (finalDecision === 'approved' || finalDecision === 'human_review') && (
        <>
          {finalDecision === 'human_review' && reviewCountdown > 0 && (
            <Card>
              <CardHeader 
                title="Review Countdown" 
                subtitle={`Waiting for action... ${reviewCountdown}s remaining`}
              />
              <CardBody>
                <div className="text-center py-8">
                  <Clock size={48} className="mx-auto text-amber-600 mb-4 animate-pulse" />
                  <p className="text-slate-600 mb-6">Review interface will be available after countdown</p>
                  <p className="text-lg font-semibold text-slate-900">{reviewCountdown}</p>
                </div>
              </CardBody>
            </Card>
          )}

          {finalDecision === 'human_review' && reviewCountdown === 0 && (
            <Card>
              <CardHeader 
                title="Pending Human Review" 
                subtitle="This invoice requires human review"
              />
              <CardBody>
                <div className="text-center py-8">
                  <Clock size={48} className="mx-auto text-amber-600 mb-4" />
                  <p className="text-slate-600 mb-6">Please go to the Review page to approve or reject this invoice.</p>
                  <Button onClick={() => navigate('/review')} className="mb-4">
                    Go to Review Page
                  </Button>
                </div>
              </CardBody>
            </Card>
          )}

          <Card>
            <CardBody>
              <div className="text-center py-12">
                <CheckCircle size={64} className="mx-auto text-green-600 mb-4" />
                <h2 className="text-2xl font-bold text-slate-900">
                  {finalDecision === 'approved' ? 'Invoice Approved' : 'Invoice Processed'}
                </h2>
                <p className="text-slate-600 mt-2">
                  {finalDecision === 'approved' 
                    ? 'Your invoice has been successfully processed and approved.'
                    : 'Your invoice has been processed.'}
                </p>
                <Button onClick={resetForm} className="mt-6">Upload Another Invoice</Button>
              </div>
            </CardBody>
          </Card>
        </>
      )}

      {processingState.status === 'error' && (finalDecision === 'rejected' || failedStageName) && !isServerError && (
        <Card>
          <CardBody>
            <div className="text-center py-12">
              <AlertCircle size={64} className="mx-auto text-red-600 mb-4" />
              <h2 className="text-2xl font-bold text-slate-900">Invoice Rejected</h2>
              <p className="text-slate-600 mt-2">
                Your invoice could not be processed. Please review the stages above for details.
              </p>
              <Button onClick={resetForm} className="mt-6">Upload Another Invoice</Button>
            </div>
          </CardBody>
        </Card>
      )}
    </div>
  )
}
