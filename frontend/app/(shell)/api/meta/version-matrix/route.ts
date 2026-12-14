import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export const dynamic = 'force-dynamic';

export async function GET(request: Request) {
  const response = await backendFetch(request, '/clusters/meta/version-matrix');
  const data = await response.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: response.status });
}
