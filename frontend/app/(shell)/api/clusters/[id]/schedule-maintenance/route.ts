import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json();
    const { title, description, window_start, window_end, pre_checks, steps, rollback_steps } = body;

    const response = await fetch(
      `${API}/clusters/${params.id}/schedule-maintenance`,
      {
        method: 'POST',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify({
          title,
          description,
          window_start,
          window_end,
          pre_checks: pre_checks || [],
          steps: steps || [],
          rollback_steps: rollback_steps || [],
        }),
      }
    );

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to schedule maintenance' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to schedule maintenance' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error scheduling maintenance:', error);
    return NextResponse.json(
      { error: error?.message || 'Internal Server Error' },
      { status: 500 }
    );
  }
}



