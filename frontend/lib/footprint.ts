/**
 * Client-side footprint summary (mirrors control-plane global-footprint classification)
 * Used when the dashboard API is unavailable but cluster list is already loaded.
 */

export type FootprintCard = {
  continent: string;
  footprint: string;
  subtitle: string;
};

function effectiveRegion(c: { region?: string; labels?: Record<string, unknown> }): string {
  const fromLabel =
    c.labels && typeof c.labels.region === 'string' ? c.labels.region.trim() : '';
  const r = (fromLabel || c.region || '').trim();
  return r || 'unknown';
}

function bucket(region: string, environment: string): 'americas' | 'emea' | 'apac' | 'gov' | 'other' {
  const r = region.toLowerCase();
  const e = (environment || '').toLowerCase();
  const govEnv = ['gov', 'government', 'regulated', 'fedramp', 'defense', 'classified', 'il5', 'il6', 'compliance'].some(
    (x) => e.includes(x)
  );
  const govReg = ['us-gov', 'govcloud', 'gov-', 'il5', 'il-central', 'sc2s', 'cvg', 'fedramp'].some((x) =>
    r.includes(x)
  );
  if (govEnv || govReg) return 'gov';
  if (r.startsWith('ap-') || r.startsWith('apac')) return 'apac';
  const apacKw = [
    'asia',
    'australia',
    'japan',
    'singapore',
    'india',
    'korea',
    'hongkong',
    'jakarta',
    'taiwan',
    'osaka',
    'tokyo',
    'mumbai',
    'sydney',
    'seoul',
    'auckland',
    'ap-south',
    'ap-northeast',
    'ap-southeast',
    'ap-east',
  ];
  if (apacKw.some((x) => r.includes(x))) return 'apac';
  if (r.startsWith('eu-') || r.startsWith('me-')) return 'emea';
  const emeaKw = [
    'europe',
    'africa',
    'london',
    'ireland',
    'frankfurt',
    'paris',
    'stockholm',
    'milan',
    'zurich',
    'telaviv',
    'dubai',
    'bahrain',
    'netherlands',
    'belgium',
    'finland',
    'norway',
    'spain',
    'italy',
    'germany',
    'france',
    'sweden',
    'poland',
    'southafrica',
    'middleeast',
    'uksouth',
    'ukwest',
  ];
  if (emeaKw.some((x) => r.includes(x))) return 'emea';
  const amerKw = [
    'americas',
    'brazil',
    'canada',
    'mexico',
    'virginia',
    'ohio',
    'oregon',
    'california',
    'texas',
    'montreal',
    'toronto',
    'sao',
    'westus',
    'eastus',
    'centralus',
    'northamerica',
    'southamerica',
  ];
  if (
    r.startsWith('us-') ||
    r.startsWith('ca-') ||
    r.startsWith('sa-') ||
    r.startsWith('na-') ||
    amerKw.some((x) => r.includes(x)) ||
    ['us', 'usa', 'north america', 'south america'].includes(r)
  ) {
    return 'americas';
  }
  return 'other';
}

function formatLine(nRegions: number, nClusters: number, unit: string): string {
  if (nClusters === 0) return `0 ${unit}`;
  const plural = nClusters === 1 ? 'cluster' : 'clusters';
  return `${nRegions} ${unit} · ${nClusters} ${plural}`;
}

function relActivity(iso: string | undefined): string {
  if (!iso) return 'No activity timestamp';
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return 'No activity timestamp';
  const secs = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (secs < 60) return `Updated ${secs}s ago`;
  if (secs < 3600) return `Updated ${Math.floor(secs / 60)}m ago`;
  if (secs < 86400) return `Updated ${Math.floor(secs / 3600)}h ago`;
  return `Updated ${Math.floor(secs / 86400)}d ago`;
}

function statsFor(
  items: Array<{ region?: string; labels?: Record<string, unknown>; updated_at?: string }>
): [number, number, string | undefined] {
  if (!items.length) return [0, 0, undefined];
  const regions = new Set(items.map((c) => effectiveRegion(c)));
  regions.delete('');
  let latest: string | undefined;
  for (const it of items) {
    if (it.updated_at && (!latest || it.updated_at > latest)) latest = it.updated_at;
  }
  return [regions.size, items.length, latest];
}

/** Build footprint cards from cluster list (same buckets as /clusters/dashboard/global-footprint). */
export function deriveFootprintFromClusters(
  clusters: Array<{ region?: string; labels?: Record<string, unknown>; environment?: string; updated_at?: string }>
): FootprintCard[] {
  const americas: typeof clusters = [];
  const emea: typeof clusters = [];
  const apac: typeof clusters = [];
  const gov: typeof clusters = [];

  for (const c of clusters) {
    const reg = effectiveRegion(c);
    const b = bucket(reg, c.environment || '');
    if (b === 'americas') americas.push(c);
    else if (b === 'emea') emea.push(c);
    else if (b === 'apac') apac.push(c);
    else gov.push(c);
  }

  const [ar, ac, am] = statsFor(americas);
  const [er, ec, em] = statsFor(emea);
  const [pr, pc, pm] = statsFor(apac);
  const [gr, gc, gm] = statsFor(gov);

  return [
    { continent: 'Americas', footprint: formatLine(ar, ac, 'regions'), subtitle: relActivity(am) },
    { continent: 'EMEA', footprint: formatLine(er, ec, 'regions'), subtitle: relActivity(em) },
    { continent: 'APAC', footprint: formatLine(pr, pc, 'regions'), subtitle: relActivity(pm) },
    { continent: 'Gov / Regulated', footprint: formatLine(gr, gc, 'enclaves'), subtitle: relActivity(gm) },
  ];
}
