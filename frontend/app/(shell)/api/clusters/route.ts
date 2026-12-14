import { NextResponse } from 'next/server';
import { backendFetch } from '@/lib/backendFetch';

export async function GET(request: Request) {
  const res = await backendFetch(request, '/clusters');
  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}

export async function POST(request: Request) {
  const payload = await request.json();
  const res = await backendFetch(request, '/clusters', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}
