/**
 * Centralized error handling utility
 * - 4xx errors: Show detailed error message from backend
 * - 5xx errors: Show generic "Internal server error" message
 * - Network errors: Show connection error message
 */

export interface ApiError {
  message: string;
  status?: number;
  isServerError: boolean;
}

/**
 * Process API error response and return user-friendly message
 */
export const getErrorMessage = async (response: Response | Error): Promise<ApiError> => {
  // Handle network errors
  if (response instanceof TypeError) {
    if (response.message === 'Failed to fetch') {
      return {
        message: 'Network error: Unable to connect to the server.',
        isServerError: false,
      };
    }
    return {
      message: response.message,
      isServerError: false,
    };
  }

  // Handle HTTP errors
  if (response instanceof Response) {
    const status = response.status;

    // 4xx errors: Show detailed message (client errors)
    if (status >= 400 && status < 500) {
      try {
        const errorData = await response.json();
        return {
          message: errorData.message || errorData.detail || `Validation error: HTTP ${status}`,
          status,
          isServerError: false,
        };
      } catch {
        return {
          message: `Error: HTTP ${status}`,
          status,
          isServerError: false,
        };
      }
    }

    // 5xx errors: Show generic message (server errors)
    if (status >= 500 && status < 600) {
      return {
        message: 'Internal server error. Please try again later.',
        status,
        isServerError: true,
      };
    }

    // Other HTTP errors
    return {
      message: `Server error: HTTP ${status}`,
      status,
      isServerError: status >= 500,
    };
  }

  return {
    message: 'An unexpected error occurred',
    isServerError: false,
  };
};

/**
 * Extract error message from Axios error or Response
 * Used in catch blocks throughout the app
 */
export const handleApiError = async (error: unknown): Promise<ApiError> => {
  if (error instanceof Response) {
    return getErrorMessage(error);
  }

  if (error instanceof Error) {
    return getErrorMessage(error);
  }

  return {
    message: 'An unexpected error occurred',
    isServerError: false,
  };
};
