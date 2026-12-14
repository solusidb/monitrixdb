import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export const dynamic = 'force-dynamic';

export async function GET(request: Request, { params }: { params: { id: string } }) {
  const r = await backendFetch(request, `/profiles/${params.id}`);
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}

export async function PUT(request: Request, { params }: { params: { id: string } }) {
  const payload = await request.json();
  const r = await backendFetch(request, `/profiles/${params.id}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}

export async function DELETE(request: Request, { params }: { params: { id: string } }) {
  const r = await backendFetch(request, `/profiles/${params.id}`, { method: 'DELETE' });
  if (r.status === 204) return NextResponse.json({}, { status: 204 });
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}
