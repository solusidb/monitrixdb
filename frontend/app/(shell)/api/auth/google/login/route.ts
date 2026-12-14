import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET() {
  // Redirect to backend Google OAuth endpoint
  const redirectUrl = `${API}/auth/google/login`;
  return NextResponse.redirect(redirectUrl);
}





















