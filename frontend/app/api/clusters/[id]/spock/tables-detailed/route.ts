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
      `${BACKEND_URL}/clusters/${params.id}/spock/tables/detailed?database=${database}&schema_name=${schema_name}`,
      {
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Request failed' }));
      return NextResponse.json({ error: error.detail || 'Failed to get tables' }, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('Error fetching detailed tables:', error);
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
  }
}

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json();
    const { database, schema_name, replication_set, only_with_pk } = body;
    
    const queryParams = new URLSearchParams({
      database: database || 'postgres',
      schema_name: schema_name || 'public',
      replication_set: replication_set || 'default',
      only_with_pk: String(only_with_pk !== false)
    }).toString();
    
    const response = await fetch(
      `${BACKEND_URL}/clusters/${params.id}/spock/tables/add-all?${queryParams}`,
      {
        method: 'POST',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Request failed' }));
      return NextResponse.json({ error: error.detail || 'Failed to add tables' }, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('Error adding all tables:', error);
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
  }
}


