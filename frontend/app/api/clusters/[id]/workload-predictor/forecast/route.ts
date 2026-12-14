import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const hours_history = searchParams.get('hours_history') || '168';
    const hours_forecast = searchParams.get('hours_forecast') || '24';

    const response = await fetch(
      `${BACKEND_URL}/clusters/${params.id}/workload-predictor/forecast?hours_history=${hours_history}&hours_forecast=${hours_forecast}`,
      {
        method: 'GET',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
      }
    );

    if (!response.ok) {
      const raw = await response.text();
      let errorData: { detail?: string | unknown[]; message?: string; error?: string } = {};
      try {
        errorData = raw ? JSON.parse(raw) : {};
      } catch {
        // Non-JSON body (e.g. HTML error page)
      }
      const detail = errorData.detail;
      let message = 'Failed to get forecast';
      if (typeof detail === 'string' && detail) message = detail;
      else if (Array.isArray(detail) && detail.length) message = detail.map((e: { msg?: string }) => e?.msg || String(e)).join('; ');
      else if (errorData.message) message = errorData.message;
      else if (errorData.error) message = errorData.error;
      else if (response.status === 502 || response.status === 504) message = 'Backend unreachable or timeout. Check that the control plane is running.';
      else if (raw && raw.length < 200 && !raw.startsWith('<')) message = raw;
      return NextResponse.json(
        { error: message },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('Error getting forecast:', error);
    const msg = error instanceof Error ? error.message : 'Internal server error';
    return NextResponse.json(
      { error: msg.includes('fetch') || msg.includes('ECONNREFUSED') ? 'Cannot reach backend. Check BACKEND_URL and that the control plane is running.' : msg },
      { status: 500 }
    );
  }
}


