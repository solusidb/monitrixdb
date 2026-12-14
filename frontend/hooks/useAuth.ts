"use client";

export function useAuth() {
  const token = () => {
    if (typeof window === 'undefined') return null;
    return localStorage.getItem('token');
  };

  return { token };
}













