import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json();
    const { create_statement, concurrent = true, database = 'postgres' } = body;

    if (!create_statement) {
      return NextResponse.json(
        { error: 'create_statement is required' },
        { status: 400 }
      );
    }

    const response = await fetch(
      `${BACKEND_URL}/clusters/${params.id}/smart-index-advisor/apply`,
      {
        method: 'POST',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          create_statement,
          concurrent,
          database,
        }),
      }
    );

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const errorMessage = errorData.detail || errorData.error || errorData.message || `Failed to apply index (${response.status})`;
      return NextResponse.json(
        { error: errorMessage, detail: errorData.detail },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('Error applying index:', error);
    return NextResponse.json(
      { error: 'Internal server error' },
      { status: 500 }
    );
  }
}

