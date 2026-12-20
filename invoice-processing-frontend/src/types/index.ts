export type ProcessingStatus = 'pending' | 'processing' | 'approved' | 'rejected' | 'human_review' | 'failed';
export type ProcessingDecision = 'approved' | 'rejected' | 'human_review' | null;
export type ProcessingStageType = 'extraction' | 'confidence_score_check' | 'required_fields_check' | 'deduction_service_call' | 'approval_layer' | 'po_update';
export type ReviewDecision = 'approved' | 'rejected';

export interface ProcessingRequest {
  request_id: string;
  source_type: 'invoice_extraction' | 'retry' | 'review';
  processing_stage: string | null;
  status: ProcessingStatus;
  extracted_fields: Record<string, any>;
  deduction_request: Record<string, any> | null;
  deduction_response: Record<string, any> | null;
  deduction_status: string | null;
  final_decision: ProcessingDecision;
  rejection_reason: string | null;
  rejection_reason_id: string | null;
  validation_report: Record<string, any> | null;
  file_path: string | null;
  original_filename: string | null;
  checksum: string | null;
  stages: ProcessingStage[];
  started_at: string;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  review_reason?: string;
  decision?: string;
  review_history?: ReviewHistoryItem[];
}

export interface ReviewHistoryItem {
  review_id: string;
  review_decision: string;
  review_sequence_number: number;
  processing_stage: string | null;
  reviewed_at: string | null;
  reason?: string;
  reason_id?: string;
}

export interface ProcessingStage {
  name: string;
  stage_name?: string;
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'skipped' | 'human_review';
  message: string | null;
  details?: string;
  attempt_number?: number;
  started_at?: string;
  completed_at?: string;
  duration?: number;
  duration_seconds?: number;
  error_type?: string | null;
  error_message?: string | null;
}

export interface InvoiceData {
  id: string;
  invoice_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  vendor_name: string | null;
  vendor_email: string | null;
  vendor_tax_id: string | null;
  gst_number: string | null;
  po_number: string | null;
  subtotal: number | null;
  tax_amount: number | null;
  tax_rate: number | null;
  total_amount: number | null;
  status: 'pending' | 'pending_review' | 'approved' | 'rejected' | 'processing' | 'failed';
  items: InvoiceItem[];
  confidence_scores?: Record<string, number>;
  created_at: string;
  updated_at: string;
}

export interface InvoiceItem {
  description: string;
  quantity: number;
  unit_price: number;
  amount: number;
}

export interface SSEEvent {
  event: string;
  data: string;
}
