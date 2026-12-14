import { NextRequest, NextResponse } from 'next/server';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const clusterId = params.id;
    const body = await request.json();

    const { query, database = 'postgres', analyze = true, verbose = false, buffers = false, format = 'json' } = body;

    if (!query || typeof query !== 'string') {
      return NextResponse.json(
        { error: 'Query is required' },
        { status: 400 }
      );
    }

    // Forward to backend API
    const backendUrl = process.env.BACKEND_URL || 'http://localhost:8000';
    const response = await fetch(`${backendUrl}/clusters/${clusterId}/queries/explain`, {
      method: 'POST',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        query,
        database,
        analyze,
        verbose,
        buffers,
        format,
      }),
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Unknown error' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to explain query' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error explaining query:', error);
    return NextResponse.json(
      { error: error.message || 'Failed to explain query' },
      { status: 500 }
    );
  }
}



















