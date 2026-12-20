import { useEffect, useState } from 'react';
import { ProcessingStage } from '../types';

export interface SSEEventData {
  event: string;
  stage?: string;
  status?: string;
  decision?: string;
  message?: string;
  data?: Record<string, any>;
  timestamp?: string;
  [key: string]: any;
}

export interface SSEResult {
  stages: ProcessingStage[];
  isStreaming: boolean;
  error: string | null;
  finalDecision: 'approved' | 'rejected' | 'human_review' | null;
  isServerError: boolean;
  requestId: string | null;
}

export const useSSE = (response: Response | null, onStage?: (stage: ProcessingStage) => void): SSEResult => {
  const [stages, setStages] = useState<ProcessingStage[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [finalDecision, setFinalDecision] = useState<'approved' | 'rejected' | 'human_review' | null>(null);
  const [isServerError, setIsServerError] = useState(false);
  const [requestId, setRequestId] = useState<string | null>(null);

  useEffect(() => {
    if (!response) {
      console.log('[useSSE] No response object provided');
      return;
    }

    console.log('[useSSE] Response received, starting stream processing...');
    setIsStreaming(true);
    setError(null);
    setFinalDecision(null);

    const processStream = async () => {
      try {
        if (!response.body) {
          setError('Failed to read response stream');
          setIsStreaming(false);
          return;
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let eventCount = 0;

        while (true) {
          const { done, value } = await reader.read();
          if (done) {
            console.log(`[SSE] Stream completed. Total events processed: ${eventCount}`);
            setIsStreaming(false);
            break;
          }

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';

          let i = 0;
          while (i < lines.length) {
            const line = lines[i];

            // Skip empty lines
            if (!line.trim()) {
              i++;
              continue;
            }

            // Look for event: line
            if (line.startsWith('event: ')) {
              const eventType = line.slice(7).trim();
              eventCount++;
              console.log(`[SSE Event #${eventCount}] Type: ${eventType}`);
              i++;

              // Next line should be data:
              if (i < lines.length && lines[i].startsWith('data: ')) {
                const dataStr = lines[i].slice(6).trim();
                i++;

                try {
                  const eventData: SSEEventData = JSON.parse(dataStr);

                  console.log(`[SSE Event #${eventCount}] Type: ${eventType}, Data:`, eventData);

                  // Handle stream_started (get request_id)
                  if (eventType === 'stream_started') {
                    if (eventData.data?.request_id) {
                      setRequestId(eventData.data.request_id);
                    }
                    continue;
                  }
                  if (eventType === 'decision_determined') {
                    const decision = eventData.decision as string;
                    if (decision && ['approved', 'rejected', 'human_review'].includes(decision)) {
                      setFinalDecision(decision as 'approved' | 'rejected' | 'human_review');
                      
                      const decisionStage: ProcessingStage = {
                        name: 'decision',
                        stage_name: 'decision',
                        status: (decision === 'rejected' ? 'failed' : 'completed') as 'pending' | 'human_review' | 'failed' | 'completed' | 'skipped',
                        message: `Decision: ${decision} - ${eventData.message || ''}`,
                        details: eventData.message,
                        attempt_number: 1,
                        started_at: eventData.timestamp || new Date().toISOString(),
                        completed_at: new Date().toISOString(),
                        duration: 0,
                        duration_seconds: 0,
                        error_type: decision === 'rejected' ? 'RejectionError' : null,
                        error_message: decision === 'rejected' ? eventData.message || null : null,
                      };

                      setStages((prev) => [...prev, decisionStage]);
                      if (onStage) {
                        onStage(decisionStage);
                      }
                    }
                    continue;
                  }

                  // Handle stream_completed
                  if (eventType === 'stream_completed') {
                    // Extract decision from either top-level or nested data
                    const decision = (eventData.decision || eventData.data?.decision) as string | undefined;
                    if (decision && ['approved', 'rejected', 'human_review'].includes(decision)) {
                      setFinalDecision(decision as 'approved' | 'rejected' | 'human_review');
                      
                      // Use top-level fields if available, fallback to nested data
                      const status = (eventData.status || eventData.data?.status || 'completed') as string;
                      const message = eventData.message || eventData.data?.message || eventData.data?.rejection_reason || '';
                      
                      const decisionStage: ProcessingStage = {
                        name: 'decision',
                        stage_name: 'decision',
                        status: (decision === 'rejected' ? 'failed' : (status === 'rejected' ? 'failed' : 'completed')) as 'pending' | 'human_review' | 'failed' | 'completed' | 'skipped',
                        message: `Decision: ${decision} - ${message}`,
                        details: message,
                        attempt_number: 1,
                        started_at: eventData.timestamp || new Date().toISOString(),
                        completed_at: new Date().toISOString(),
                        duration: 0,
                        duration_seconds: 0,
                        error_type: decision === 'rejected' ? 'RejectionError' : null,
                        error_message: decision === 'rejected' ? message : null,
                      };
                      
                      setStages((prev) => [...prev, decisionStage]);
                      if (onStage) {
                        onStage(decisionStage);
                      }
                    }
                    
                    setIsStreaming(false);
                    continue;
                  }

                  // Handle stream_failed
                  if (eventType === 'stream_failed') {
                    setIsStreaming(false);
                    setError(eventData.message || 'Stream processing failed');
                    setFinalDecision('rejected');
                    continue;
                  }

                  // Handle unable_to_process (500-level server errors)
                  if (eventType === 'unable_to_process') {
                    setIsStreaming(false);
                    setError(eventData.message || 'Internal server error. Please try again later.');
                    setIsServerError(true);
                    // Don't set finalDecision - leave it null so error shows as a server error, not rejection
                    continue;
                  }

                  // Extract stage information if present
                  if (eventData.stage) {
                    const stageName = eventData.stage;
                    // For stage_started events, status should be 'processing'
                    // For stage_completed events, use the provided status or default to 'completed'
                    const statusValue = eventType === 'stage_started' 
                      ? 'processing'
                      : (eventData.status || 'completed') as 'pending' | 'human_review' | 'failed' | 'completed' | 'skipped' | 'processing';
                    
                    console.log(`[SSE Event #${eventCount}] Stage Event - Name: ${stageName}, Status: ${statusValue}, Message: ${eventData.message}`);
                    
                    const newStage: ProcessingStage = {
                      name: stageName,
                      stage_name: stageName,
                      status: statusValue,
                      message: eventData.message || null,
                      details: eventData.message,
                      attempt_number: 1,
                      started_at: eventData.timestamp || new Date().toISOString(),
                      completed_at: new Date().toISOString(),
                      duration: 0,
                      duration_seconds: 0,
                      error_type: null,
                      error_message: null,
                    };

                    setStages((prev) => {
                      const existing = prev.find((s) => s.name === stageName);
                      if (existing) {
                        console.log(`[SSE Stage] Updating existing stage: ${stageName}`);
                        return prev.map((s) =>
                          s.name === stageName ? newStage : s
                        );
                      }
                      console.log(`[SSE Stage] Adding new stage: ${stageName}. Total stages: ${prev.length + 1}. IsDeduction: ${stageName.startsWith('deduction_')}`);
                      return [...prev, newStage];
                    });

                    if (onStage) {
                      onStage(newStage);
                    }
                  }
                } catch (parseError) {
                  console.error('Failed to parse SSE event:', parseError, dataStr);
                  i++;
                }
              } else {
                i++;
              }
            } else {
              i++;
            }
          }
        }
      } catch (err) {
        const errorMsg = err instanceof Error ? err.message : 'Unknown error';
        console.error('Stream error:', errorMsg);
        setError(errorMsg);
        setIsStreaming(false);
      }
    };

    processStream();

    return () => {
      setIsStreaming(false);
    };
  }, [response]);

  return { stages, isStreaming, error, finalDecision, isServerError, requestId } as SSEResult;
};
