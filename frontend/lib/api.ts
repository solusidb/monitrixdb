import axios, { AxiosInstance } from 'axios';

/** Browser talks same-origin `/api/*` (Next rewrite → control-plane). Server uses Docker DNS. */
function resolveBaseURL(): string {
  if (typeof window !== 'undefined') {
    return '/api';
  }
  return (
    process.env.BACKEND_URL ||
    process.env.NEXT_PUBLIC_CONTROL_PLANE_URL ||
    'http://localhost:8000'
  );
}

export const api: AxiosInstance = axios.create({
  baseURL: resolveBaseURL(),
  withCredentials: true,
  timeout: 30000, // 30 second default timeout (dashboard /clusters can be slow)
});

api.interceptors.request.use((config) => {
  if (typeof window !== 'undefined') {
    const token = localStorage.getItem('token');
    if (token) {
      config.headers.set('Authorization', `Bearer ${token}`);
    }
    // Multi-tenant: platform admin can scope requests to one organization
    const orgId = localStorage.getItem('activeOrganizationId');
    if (orgId) {
      config.headers.set('X-Organization-Id', orgId);
    }
  }
  return config;
});

api.interceptors.response.use(
  (r) => r,
  (e) => {
    // Preserve full error object for better error handling
    if (e.response) {
      return Promise.reject({
        response: e.response,
        message: e.message,
        ...e
      });
    }
    return Promise.reject(e);
  }
);

// Export default as well for compatibility
export default api;
