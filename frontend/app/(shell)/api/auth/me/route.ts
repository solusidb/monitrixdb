import { NextRequest, NextResponse } from 'next/server';

const API =
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_CONTROL_PLANE_URL ||
  'http://127.0.0.1:8000';

// Force dynamic rendering since we use request.headers
export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export async function GET(request: NextRequest) {
  try {
    // Get Authorization header from request
    const authHeader = request.headers.get('Authorization');
    
    const headers: HeadersInit = {
      'Content-Type': 'application/json',
    };
    
    // Forward Authorization header if present
    if (authHeader) {
      headers['Authorization'] = authHeader;
    }
    
    const response = await fetch(`${API}/auth/me`, {
      method: 'GET',
      headers,
      credentials: 'include',
      cache: 'no-store',
    });

    // Check content type before parsing
    const contentType = response.headers.get('content-type') || '';
    
    if (contentType.includes('application/json')) {
      const data = await response.json();
      return NextResponse.json(data, { status: response.status });
    }
    
    // Handle non-JSON response
    const text = await response.text();
    return NextResponse.json(
      { detail: text || 'Authentication check failed', authenticated: false },
      { status: response.status || 401 }
    );
  } catch (error: any) {
    console.error('Auth /me API error:', error);
    return NextResponse.json(
      { detail: error?.message || 'Failed to verify authentication', authenticated: false },
      { status: 500 }
    );
  }
}































