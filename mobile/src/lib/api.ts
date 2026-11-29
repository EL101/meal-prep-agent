import { config } from './config';
import { requireSupabase } from './supabase';

export type Me = {
  id: string;
  email: string | null;
  created_at: string;
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** The parsed JSON error body, when there was one. */
    readonly body?: unknown,
  ) {
    super(message);
  }
}

// Calls the backend with the signed-in user's Supabase access token. The backend verifies it
// against Supabase's JWKS (backend/app/services/auth.py).
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { data } = await requireSupabase().auth.getSession();
  const token = data.session?.access_token;
  if (!token) {
    throw new ApiError(401, 'Not signed in');
  }
  const headers = new Headers(init.headers);
  headers.set('Authorization', `Bearer ${token}`);
  headers.set('Accept', 'application/json');
  // FormData sets its own multipart Content-Type, boundary included.
  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetch(`${config.apiUrl}${path}`, { ...init, headers });
  if (!response.ok) {
    let detail = response.statusText;
    let body: unknown;
    try {
      body = await response.json();
      const d = (body as { detail?: unknown } | null)?.detail;
      if (typeof d === 'string') detail = d;
      else if (typeof (d as { message?: unknown } | null)?.message === 'string') {
        detail = (d as { message: string }).message;
      }
    } catch {
      // Not JSON; keep the status text.
    }
    throw new ApiError(response.status, detail || `Request failed (${response.status})`, body);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

// The first call for a new account also creates the backend's user row.
export const getMe = () => apiFetch<Me>('/me');
