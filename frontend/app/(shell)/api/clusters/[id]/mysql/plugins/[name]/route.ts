import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export const dynamic = 'force-dynamic';

export async function DELETE(
  request: Request,
  { params }: { params: { id: string; name: string } }
) {
  const r = await backendFetch(
    request,
    `/clusters/${params.id}/mysql/plugins/${encodeURIComponent(params.name)}`,
    { method: 'DELETE' }
  );
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}
