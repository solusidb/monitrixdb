import { NextResponse } from 'next/server';

const API = process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const url = new URL(request.url);
    const limit = url.searchParams.get('limit') ?? '25';

    const response = await fetch(
      `${API}/clusters/${params.id}/metrics/postgresql/top-queries?limit=${encodeURIComponent(limit)}`,
      {
        method: 'GET',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
          'Content-Type': 'application/json',
        },
        cache: 'no-store',
      }
    );

    if (!response.ok) {
      let errorMessage = `Failed to fetch top queries (${response.status})`;
      try {
        const errorBody = await response.json();
        errorMessage =
          errorBody?.detail ||
          errorBody?.error?.message ||
          errorBody?.error ||
          errorMessage;
      } catch {
        // ignore parsing errors
      }

      return NextResponse.json(
        {
          error: {
            message: errorMessage,
          },
        },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data, { status: response.status });
  } catch (error: any) {
    // Check if it's a connection error
    const isConnectionError = error?.code === 'ECONNREFUSED' || error?.message?.includes('fetch failed') || error?.message?.includes('ECONNREFUSED');
    return NextResponse.json(
      {
        error: {
          message: isConnectionError 
            ? 'Backend server is not reachable. Please ensure the control-plane backend is running on ' + API
            : (error?.message || 'Network error: Failed to fetch top queries'),
        },
      },
      { status: isConnectionError ? 503 : 500 }
    );
  }
}













