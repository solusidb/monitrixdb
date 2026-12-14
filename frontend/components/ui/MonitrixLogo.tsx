"use client";

import { useState } from 'react';

interface MonitrixLogoProps {
  className?: string;
  /** Full wordmark (default) or square app icon */
  variant?: 'full' | 'icon';
  alt?: string;
}

export function MonitrixLogo({
  className = 'h-32 w-auto',
  variant = 'full',
  alt = 'MonitrixDB',
}: MonitrixLogoProps) {
  const [imageError, setImageError] = useState(false);
  const src = variant === 'icon' ? '/icon.png' : '/logo.png';

  if (imageError) {
    return (
      <div className={`flex items-center gap-2 ${className}`}>
        <span className="text-xl font-bold tracking-tight text-slate-800 dark:text-white">
          Monitrix<span className="text-cyan-400">DB</span>
        </span>
      </div>
    );
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      className={className}
      style={{ objectFit: 'contain' }}
      onError={() => setImageError(true)}
    />
  );
}
