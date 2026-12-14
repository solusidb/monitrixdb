import { NextResponse } from 'next/server';

export const dynamic = 'force-dynamic';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';
export async function GET(request: Request) {
  const r = await fetch(`${API}/advisors`);
  return NextResponse.json(await r.json(), { status: r.status });
}































