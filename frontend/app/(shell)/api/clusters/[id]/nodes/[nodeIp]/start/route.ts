import { NextRequest, NextResponse } from 'next/server';

const CONTROL_PLANE_URL = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string; nodeIp: string } }
) {
  try {
    const response = await fetch(
      `${CONTROL_PLANE_URL}/clusters/${params.id}/nodes/${encodeURIComponent(params.nodeIp)}/start`,
      {
        method: 'POST',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
          'Content-Type': 'application/json',
        },
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ error: 'Failed to start node' }));
      return NextResponse.json(
        { error: error.error || error.detail || 'Failed to start node' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json(
      { error: error.message || 'Failed to start node' },
      { status: 500 }
    );
  }
}

