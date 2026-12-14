import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  try {
    const resolved = params instanceof Promise ? await params : params;
    const res = await backendFetch(
      request,
      `/clusters/${resolved.id}/redis/backup/retention/policy`
    );
    const data = await res.json().catch(() => ({ detail: res.statusText }));
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    return NextResponse.json(
      { error: error.message || 'Failed to get retention policy' },
      { status: 500 }
    );
  }
}

export async function PUT(
  request: Request,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  try {
    const resolved = params instanceof Promise ? await params : params;
    const body = await request.json();
    const res = await backendFetch(
      request,
      `/clusters/${resolved.id}/redis/backup/retention/policy`,
      {
        method: 'PUT',
        body: JSON.stringify(body),
      }
    );
    const data = await res.json().catch(() => ({ detail: res.statusText }));
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    return NextResponse.json(
      { error: error.message || 'Failed to update retention policy' },
      { status: 500 }
    );
  }
}
