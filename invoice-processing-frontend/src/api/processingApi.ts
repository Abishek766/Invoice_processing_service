import client from './client';
import type { ProcessingRequest, ReviewDecision } from '../types';

export interface DashboardStats {
  total_invoices: number;
  pending_review_count: number;
  successfully_processed_count: number;
  failed_count: number;
}

export interface RecentInvoice {
  request_id: string;
  document_name: string;
  status: string;
  created_at: string;
}

export interface DashboardResponse {
  stats: DashboardStats;
  recent_invoices: RecentInvoice[];
}

export const processingApi = {
  /**
   * Upload and process a new invoice
   */
  uploadInvoice: async (file: File): Promise<Response> => {
    const formData = new FormData();
    formData.append('source_type', 'invoice_extraction');
    formData.append('invoice', file);
    
    return fetch(`${client.defaults.baseURL}/processing_invoice`, {
      method: 'POST',
      body: formData,
    });
  },

  /**
   * Get dashboard statistics and recent invoices (paginated)
   * Endpoint: GET /get_processing_invoice?limit=50&offset=0
   */
  getDashboardData: async (limit: number = 50, offset: number = 0): Promise<DashboardResponse> => {
    const { data } = await client.get<DashboardResponse>(
      `/get_processing_invoice?limit=${limit}&offset=${offset}`
    );
    return data;
  },

  /**
   * Get detailed processing request by request_id (path parameter)
   * Endpoint: GET /get_processing_invoice/{request_id}
   */
  getProcessingRequest: async (requestId: string): Promise<ProcessingRequest> => {
    const { data } = await client.get<ProcessingRequest>(
      `/get_processing_invoice/${requestId}`
    );
    return data;
  },

  /**
   * Submit a retry for a failed request
   */
  retryProcessing: async (requestId: string): Promise<Response> => {
    const formData = new FormData();
    formData.append('source_type', 'retry');
    formData.append('request_id', requestId);
    
    return fetch(`${client.defaults.baseURL}/processing_invoice`, {
      method: 'POST',
      body: formData,
    });
  },

  /**
   * Submit human review decision
   */
  submitReviewDecision: async (
    requestId: string,
    stage: string,
    review: ReviewDecision,
    reason?: string,
    reasonId?: string
  ): Promise<Response> => {
    const formData = new FormData();
    formData.append('source_type', 'review');
    formData.append('request_id', requestId);
    formData.append('processing_stage', stage);
    formData.append('review', review);
    
    console.log('[submitReviewDecision] Sending:', {
      source_type: 'review',
      request_id: requestId,
      processing_stage: stage,
      review: review,
      reason: reason || null,
    });
    
    if (reason) formData.append('reason', reason);
    if (reasonId) formData.append('reason_id', reasonId);
    
    return fetch(`${client.defaults.baseURL}/processing_invoice`, {
      method: 'POST',
      body: formData,
    });
  },
};
