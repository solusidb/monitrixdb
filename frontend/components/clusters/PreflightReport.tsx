'use client';

export interface PreflightCheckItem {
  ok: boolean;
  detail: string;
  mode?: string;
  version?: string | null;
  free_gb?: number;
  total_mb?: number;
  cores?: number;
}

export interface PreflightResult {
  passed: boolean;
  os: {
    id: string;
    version: string;
    pretty: string;
    kernel: string;
    arch: string;
  };
  checks: {
    ssh: PreflightCheckItem;
    sudo: PreflightCheckItem;
    python3: PreflightCheckItem;
    systemd: PreflightCheckItem;
    disk: PreflightCheckItem;
    memory: PreflightCheckItem;
    cpu: PreflightCheckItem;
  };
  warnings: string[];
  errors: string[];
}

export function PreflightReport({ result, host }: { result: PreflightResult; host?: string }) {
  const { checks } = result;
  const items: Array<[string, PreflightCheckItem, boolean]> = [
    ['SSH', checks.ssh, true],
    ['Sudo', checks.sudo, true],
    ['Python 3', checks.python3, true],
    ['systemd', checks.systemd, false],
    ['CPU / RAM', { ok: checks.memory.ok && checks.cpu.ok, detail: `${checks.cpu.detail} · ${checks.memory.detail}` }, false],
    ['Disk', checks.disk, false],
  ];

  return (
    <div
      data-testid="preflight-report"
      className={`rounded-lg border p-3 text-xs ${
        result.passed
          ? 'border-green-300 bg-green-50 text-green-900 dark:border-green-800 dark:bg-green-950/30 dark:text-green-200'
          : 'border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950/30 dark:text-red-200'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
        <span>
          {result.passed ? '✓ Preflight passed' : '✗ Preflight issues found'}
          {host ? ` — ${host}` : ''}
        </span>
        {result.os?.pretty && (
          <span className="font-normal opacity-80">
            {result.os.pretty}
            {result.os.arch ? ` (${result.os.arch})` : ''}
          </span>
        )}
      </div>
      <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3">
        {items.map(([label, item, required]) => (
          <div key={label} className="min-w-0 rounded border border-black/10 bg-white/70 px-2.5 py-1.5 dark:border-white/10 dark:bg-neutral-900/50">
            <div className="flex items-center justify-between font-medium">
              <span>{label}</span>
              <span
                className={
                  item.ok
                    ? 'text-green-600 dark:text-green-400'
                    : required
                    ? 'text-red-600 dark:text-red-400'
                    : 'text-amber-600 dark:text-amber-400'
                }
              >
                {item.ok ? 'OK' : required ? 'FAIL' : 'WARN'}
              </span>
            </div>
            <div className="mt-0.5 truncate opacity-80" title={item.detail}>
              {item.detail}
            </div>
          </div>
        ))}
      </div>
      {result.errors.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-4 text-red-700 dark:text-red-300">
          {result.errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
      {result.warnings.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-4 text-amber-800 dark:text-amber-300">
          {result.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
