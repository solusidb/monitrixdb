import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  try {
    const resolved = params instanceof Promise ? await params : params;
    const res = await backendFetch(
      request,
      `/clusters/${resolved.id}/redis/backup/retention/apply`,
      { method: 'POST', body: '{}' }
    );
    const data = await res.json().catch(() => ({ detail: res.statusText }));
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    return NextResponse.json(
      { error: error.message || 'Failed to apply retention policy' },
      { status: 500 }
    );
  }
}
