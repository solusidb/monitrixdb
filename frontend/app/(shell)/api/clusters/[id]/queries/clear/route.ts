import { NextRequest, NextResponse } from 'next/server';

export const dynamic = 'force-dynamic';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const clusterId = params.id;
    const controlPlaneUrl = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    const authorization = request.headers.get('Authorization');
    const cookie = request.headers.get('cookie');
    if (authorization) headers.Authorization = authorization;
    if (cookie) headers.cookie = cookie;

    const response = await fetch(`${controlPlaneUrl}/clusters/${clusterId}/queries/clear`, {
      method: 'POST',
      headers,
      cache: 'no-store',
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Failed to clear queries' }));
      const message = error.detail || error.error || 'Failed to clear queries';
      return NextResponse.json(
        { error: message, detail: message },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error clearing queries:', error);
    return NextResponse.json(
      { error: error.message || 'Internal server error' },
      { status: 500 }
    );
  }
}






