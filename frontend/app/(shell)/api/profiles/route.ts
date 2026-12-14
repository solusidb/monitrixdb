import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export const dynamic = 'force-dynamic';

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const project_id = searchParams.get('project_id');
  const path = project_id
    ? `/profiles?project_id=${encodeURIComponent(project_id)}`
    : '/profiles';
  const r = await backendFetch(request, path);
  const data = await r.json().catch(() => []);
  return NextResponse.json(data, { status: r.status });
}

export async function POST(request: Request) {
  const body = await request.json();
  const r = await backendFetch(request, '/profiles', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({ detail: 'Invalid response' }));
  return NextResponse.json(data, { status: r.status });
}
