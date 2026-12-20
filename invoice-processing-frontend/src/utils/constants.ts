export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

export const PROCESSING_STAGES = [
  'extraction',
  'confidence_score_check',
  'required_fields_check',
  'deduction_service_call',
  'approval_layer',
  'po_update',
] as const;

export const STATUS_CONFIG: Record<string, { label: string; color: string; bgColor: string }> = {
  pending: {
    label: 'Pending',
    color: 'text-gray-600',
    bgColor: 'bg-gray-100',
  },
  processing: {
    label: 'Processing',
    color: 'text-blue-600',
    bgColor: 'bg-blue-100',
  },
  approved: {
    label: 'Approved',
    color: 'text-green-600',
    bgColor: 'bg-green-100',
  },
  rejected: {
    label: 'Rejected',
    color: 'text-red-600',
    bgColor: 'bg-red-100',
  },
  human_review: {
    label: 'Human Review',
    color: 'text-orange-600',
    bgColor: 'bg-orange-100',
  },
  failed: {
    label: 'Failed',
    color: 'text-red-600',
    bgColor: 'bg-red-100',
  },
};

export const STAGE_DISPLAY_NAMES: Record<string, string> = {
  extraction: 'Invoice Extraction',
  confidence_score_check: 'Confidence Check',
  required_fields_check: 'Required Fields Check',
  deduction_service_call: 'Deduction Service',
  approval_layer: 'Approval Validation',
  po_update: 'PO Update',
};
