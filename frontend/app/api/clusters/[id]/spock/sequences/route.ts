import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database') || 'postgres';
    const schema_name = searchParams.get('schema_name') || 'public';
    
    const response = await fetch(
      `${BACKEND_URL}/clusters/${params.id}/spock/sequences?database=${database}&schema_name=${schema_name}`,
      {
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Request failed' }));
      return NextResponse.json({ error: error.detail || 'Failed to get sequences' }, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('Error fetching sequences:', error);
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
  }
}

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json();
    const { action, ...rest } = body;
    
    let endpoint = '';
    if (action === 'configure') {
      endpoint = `/clusters/${params.id}/spock/sequences/configure`;
    } else if (action === 'create-safe') {
      endpoint = `/clusters/${params.id}/spock/sequences/create-safe`;
    } else {
      return NextResponse.json({ error: 'Invalid action' }, { status: 400 });
    }
    
    const queryParams = new URLSearchParams(rest).toString();
    const response = await fetch(`${BACKEND_URL}${endpoint}?${queryParams}`, {
      method: 'POST',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Request failed' }));
      return NextResponse.json({ error: error.detail || 'Operation failed' }, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('Error with sequence operation:', error);
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
  }
}


