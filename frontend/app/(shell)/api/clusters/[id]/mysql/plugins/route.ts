import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export const dynamic = 'force-dynamic';

export async function GET(request: Request, { params }: { params: { id: string } }) {
  const r = await backendFetch(request, `/clusters/${params.id}/mysql/plugins`);
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}

export async function POST(request: Request, { params }: { params: { id: string } }) {
  const body = await request.json();
  const r = await backendFetch(request, `/clusters/${params.id}/mysql/plugins`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}
