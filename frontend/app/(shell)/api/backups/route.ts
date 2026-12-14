import { NextResponse } from 'next/server';
const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';
export async function GET(request: Request) {
  const r = await fetch(`${API}/backups`);
  return NextResponse.json(await r.json(), { status: r.status });
}
export async function POST(request: Request) {
  const body = await request.json();
  const r = await fetch(`${API}/backups/clusters/${body.cluster_id}/backup-now`, {
    method: 'POST',
    headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  });
  return NextResponse.json(await r.json(), { status: r.status });
}















