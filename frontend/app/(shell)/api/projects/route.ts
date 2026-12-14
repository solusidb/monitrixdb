import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export const dynamic = 'force-dynamic';

export async function GET(request: Request) {
  const r = await backendFetch(request, '/projects/default');
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}
