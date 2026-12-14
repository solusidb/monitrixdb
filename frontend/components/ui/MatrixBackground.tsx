"use client";

import { useEffect, useRef } from 'react';

interface MatrixBackgroundProps {
  className?: string;
}

const DATABASE_COMMANDS = [
  'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'CREATE', 'DROP', 'ALTER',
  'GRANT', 'REVOKE', 'COMMIT', 'ROLLBACK', 'BEGIN', 'TRANSACTION',
  'VACUUM', 'ANALYZE', 'EXPLAIN', 'INDEX', 'TABLE', 'DATABASE',
  'CONSTRAINT', 'FOREIGN KEY', 'PRIMARY KEY', 'UNIQUE', 'CHECK',
  'VIEW', 'TRIGGER', 'FUNCTION', 'PROCEDURE', 'SCHEMA', 'SEQUENCE',
  'COPY', 'BACKUP', 'RESTORE', 'REPLICATION', 'STREAMING', 'WAL',
  'CHECKPOINT', 'SHOW', 'DESCRIBE', 'USE', 'SHOW TABLES',
  'SHOW DATABASES', 'SHOW INDEXES', 'SHOW PROCESSLIST',
  'pg_stat_activity', 'pg_database', 'pg_tables', 'pg_indexes',
  'pg_stat_statements', 'pg_locks', 'pg_stat_replication',
  'pg_settings', 'pg_config', 'pg_ctl', 'pg_dump', 'pg_restore',
  'psql', 'createdb', 'dropdb', 'CREATE USER', 'ALTER USER',
  'DROP USER', 'CREATE ROLE', 'GRANT CONNECT', 'GRANT USAGE',
  'SET ROLE', 'SET SESSION', 'LOCK TABLE', 'UNLOCK TABLE',
  'TRUNCATE', 'REINDEX', 'CLUSTER', 'ANALYZE', 'VACUUM FULL',
  'EXPLAIN ANALYZE', 'EXPLAIN VERBOSE', 'PREPARE', 'EXECUTE',
  'DEALLOCATE', 'FETCH', 'CURSOR', 'DECLARE', 'OPEN', 'CLOSE',
];

// Generate random characters for Matrix effect
const CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@#$%^&*()_+-=[]{}|;:,.<>?';

function getRandomChar() {
  return CHARS[Math.floor(Math.random() * CHARS.length)];
}

interface Drop {
  y: number;
  speed: number;
  chars: string[];
  command: string;
  commandIndex: number;
}

export function MatrixBackground({ className = '' }: MatrixBackgroundProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    // Matrix rain effect
    const fontSize = 20; // Smaller font size
    let columns = Math.floor(window.innerWidth / fontSize);
    const drops: Drop[] = [];

    // Initialize drops
    for (let i = 0; i < columns; i++) {
      const command = DATABASE_COMMANDS[Math.floor(Math.random() * DATABASE_COMMANDS.length)];
      const dropLength = Math.floor(Math.random() * 15) + 10; // 10-25 characters
      const chars: string[] = [];
      
      // Fill with random chars initially
      for (let j = 0; j < dropLength; j++) {
        chars.push(getRandomChar());
      }
      
      drops.push({
        y: Math.random() * -500 - 200, // Start at different heights
        speed: Math.random() * 2 + 1.5, // Faster speed: 1.5-3.5
        chars,
        command,
        commandIndex: 0,
      });
    }

    // Set canvas size with device pixel ratio for sharper rendering
    const resizeCanvas = () => {
      const dpr = window.devicePixelRatio || 1;
      const displayWidth = window.innerWidth;
      const displayHeight = window.innerHeight;
      
      // Set actual canvas size (physical pixels)
      canvas.width = displayWidth * dpr;
      canvas.height = displayHeight * dpr;
      
      // Set display size (CSS pixels)
      canvas.style.width = `${displayWidth}px`;
      canvas.style.height = `${displayHeight}px`;
      
      // Scale context to match device pixel ratio
      ctx.scale(dpr, dpr);
      
      // Recalculate columns after resize (use display width, not canvas width)
      const newColumns = Math.floor(displayWidth / fontSize);
      columns = newColumns;
      // Adjust drops array if needed
      while (drops.length < newColumns) {
        const command = DATABASE_COMMANDS[Math.floor(Math.random() * DATABASE_COMMANDS.length)];
        const dropLength = Math.floor(Math.random() * 15) + 10;
        const chars: string[] = [];
        for (let j = 0; j < dropLength; j++) {
          chars.push(getRandomChar());
        }
        drops.push({
          y: Math.random() * -500 - 200,
          speed: Math.random() * 2 + 1.5,
          chars,
          command,
          commandIndex: 0,
        });
      }
      while (drops.length > newColumns) {
        drops.pop();
      }
    };
    
    resizeCanvas();
    window.addEventListener('resize', resizeCanvas);

    // Animation function
    const draw = () => {
      // Get display dimensions (CSS pixels, not physical pixels)
      const displayWidth = window.innerWidth;
      const displayHeight = window.innerHeight;
      
      // Semi-transparent black background for fade effect - much lighter for better text visibility
      ctx.fillStyle = 'rgba(0, 0, 0, 0.01)';
      ctx.fillRect(0, 0, displayWidth, displayHeight);

      // Set text properties - optimized for sharp rendering
      ctx.font = `bold ${fontSize}px 'Courier New', 'Monaco', 'Consolas', monospace`;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      // Disable image smoothing for sharper text rendering
      ctx.imageSmoothingEnabled = false;

      // Draw each column
      for (let i = 0; i < columns; i++) {
        const drop = drops[i];
        if (!drop) continue;

        const x = i * fontSize;

        // Update command index to show database command characters
        if (Math.random() < 0.02) {
          // Occasionally update the command
          drop.command = DATABASE_COMMANDS[Math.floor(Math.random() * DATABASE_COMMANDS.length)];
          drop.commandIndex = 0;
        }

        // Draw only the first character (head) - no trail
        const charY = drop.y;
        
        // Only draw if visible on screen
        if (charY > -fontSize && charY < window.innerHeight + fontSize) {
          // Determine which character to show from database command
          // Cycle through command characters as it falls
          const commandCharIndex = Math.floor((Math.abs(drop.y) + 500) / (fontSize * 2)) % drop.command.length;
          const charToShow = drop.command[commandCharIndex] || drop.command[0];

          // Bright Matrix green with dark stroke for visibility
          ctx.fillStyle = '#00ff88';
          ctx.strokeStyle = '#001100';
          ctx.lineWidth = 1.5;
          ctx.lineJoin = 'round';
          ctx.miterLimit = 2;
          // Draw stroke first, then fill for sharp edges
          ctx.strokeText(charToShow, x, charY);
          ctx.fillText(charToShow, x, charY);
        }

        // Move drop down
        drop.y += drop.speed;

        // Reset drop if it goes off screen
        if (drop.y > window.innerHeight + fontSize) {
          drop.y = -Math.random() * 500 - 200;
          drop.speed = Math.random() * 2 + 1.5;
          drop.command = DATABASE_COMMANDS[Math.floor(Math.random() * DATABASE_COMMANDS.length)];
          drop.commandIndex = 0;
          // Regenerate random chars
          for (let j = 0; j < drop.chars.length; j++) {
            drop.chars[j] = getRandomChar();
          }
        }
      }
    };

    // Start animation - faster frame rate for smoother motion
    const interval = setInterval(draw, 30); // Faster: 30ms for smoother animation

    // Cleanup
    return () => {
      clearInterval(interval);
      window.removeEventListener('resize', resizeCanvas);
    };
  }, []);

  return (
    <div className={`fixed inset-0 z-[1] pointer-events-none ${className}`}>
      <canvas
        ref={canvasRef}
        className="w-full h-full"
        style={{ 
          opacity: 0.95,
          imageRendering: 'crisp-edges'
        }}
      />
    </div>
  );
}
