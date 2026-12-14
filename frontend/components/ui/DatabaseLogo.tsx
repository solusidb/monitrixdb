"use client";

export function DatabaseLogo({ className = "h-16 w-16" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 100 100"
      className={className}
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      <defs>
        <linearGradient id="logoGradient" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#06b6d4" />
          <stop offset="50%" stopColor="#3b82f6" />
          <stop offset="100%" stopColor="#8b5cf6" />
        </linearGradient>
      </defs>
      
      {/* Hexagonal network structure */}
      <g stroke="url(#logoGradient)" strokeWidth="2" fill="none">
        {/* Outer hexagon */}
        <path
          d="M50 15 L75 30 L75 55 L50 70 L25 55 L25 30 Z"
          strokeWidth="2.5"
        />
        
        {/* Internal network lines */}
        <line x1="50" y1="15" x2="50" y2="70" />
        <line x1="25" y1="30" x2="75" y2="55" />
        <line x1="25" y1="55" x2="75" y2="30" />
        <line x1="37.5" y1="42.5" x2="62.5" y2="42.5" />
        <line x1="37.5" y1="42.5" x2="50" y2="30" />
        <line x1="62.5" y1="42.5" x2="50" y2="30" />
        <line x1="37.5" y1="42.5" x2="50" y2="55" />
        <line x1="62.5" y1="42.5" x2="50" y2="55" />
      </g>
      
      {/* Nodes (circles) */}
      <g fill="url(#logoGradient)">
        {/* Corner nodes */}
        <circle cx="50" cy="15" r="4" />
        <circle cx="75" cy="30" r="4" />
        <circle cx="75" cy="55" r="4" />
        <circle cx="50" cy="70" r="4" />
        <circle cx="25" cy="55" r="4" />
        <circle cx="25" cy="30" r="4" />
        
        {/* Center node */}
        <circle cx="50" cy="42.5" r="5" />
        
        {/* Internal nodes */}
        <circle cx="37.5" cy="42.5" r="3.5" />
        <circle cx="62.5" cy="42.5" r="3.5" />
        <circle cx="50" cy="30" r="3" />
        <circle cx="50" cy="55" r="3" />
      </g>
    </svg>
  );
}

