import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const pending = searchParams.get('include_pending_alerts') ?? 'true';
    const response = await fetch(
      `${BACKEND_URL}/clusters/${params.id}/observability/snapshot?include_pending_alerts=${pending}`,
      {
        method: 'GET',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
      }
    );

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const detail = errorData.detail;
      let message = 'Failed to load observability snapshot';
      if (typeof detail === 'string' && detail) message = detail;
      else if (Array.isArray(detail) && detail.length)
        message = detail.map((e: { msg?: string }) => e?.msg || String(e)).join('; ');
      return NextResponse.json({ error: message }, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('observability snapshot:', error);
    const msg = error instanceof Error ? error.message : 'Internal server error';
    return NextResponse.json(
      {
        error:
          msg.includes('fetch') || msg.includes('ECONNREFUSED')
            ? 'Cannot reach backend. Check BACKEND_URL.'
            : msg,
      },
      { status: 500 }
    );
  }
}
