import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database');
    const username = searchParams.get('username');
    const state = searchParams.get('state');
    const min_duration_seconds = searchParams.get('min_duration_seconds');

    const queryParams = new URLSearchParams();
    if (database) queryParams.append('database', database);
    if (username) queryParams.append('username', username);
    if (state) queryParams.append('state', state);
    if (min_duration_seconds) queryParams.append('min_duration_seconds', min_duration_seconds);

    const url = `${API}/clusters/${params.id}/connections${queryParams.toString() ? '?' + queryParams.toString() : ''}`;
    const res = await fetch(url, {
      method: 'GET',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
    });

    const data = await res.json();
    
    // If the response is not OK, return error with proper structure
    if (!res.ok) {
      return NextResponse.json(
        { 
          error: data.detail || data.error || `HTTP ${res.status}: ${res.statusText}`,
          detail: data.detail,
          errorData: data
        },
        { status: res.status }
      );
    }
    
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    return NextResponse.json(
      { 
        error: error.message || 'Failed to fetch connections',
        detail: error.message
      },
      { status: 500 }
    );
  }
}


