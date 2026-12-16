export const MAX_CENTS = 99_999_999_999n;

/**
 * Parse a decimal string of integer cents safely to BigInt (never float).
 */
export function parseCentsBigInt(raw: string | bigint | number | null | undefined): bigint {
  if (typeof raw === "bigint") return raw;
  if (typeof raw === "number") return BigInt(Math.trunc(raw));
  if (!raw || typeof raw !== "string") return 0n;
  const trimmed = raw.trim();
  if (!/^-?\d+$/.test(trimmed)) return 0n;
  return BigInt(trimmed);
}

/**
 * Parse user-typed Brazilian currency (e.g. "1.234,56", "1234.56", "-50,5", "100")
 * into exact signed integer centavos string without any floating-point arithmetic.
 */
export function parseBrlToCentsString(
  raw: string,
  options: { allowNegative?: boolean; allowZero?: boolean } = {},
): string | null {
  const { allowNegative = false, allowZero = true } = options;
  let s = raw.trim().replace(/^R\$\s*/i, "").replace(/\s+/g, "");
  if (!s) return null;

  let negative = false;
  if (s.startsWith("-")) {
    if (!allowNegative) return null;
    negative = true;
    s = s.slice(1);
  } else if (s.startsWith("+")) {
    s = s.slice(1);
  }

  if (!s) return null;

  let intPart = "";
  let fracPart = "";

  if (s.includes(",") && s.includes(".")) {
    const lastComma = s.lastIndexOf(",");
    const lastDot = s.lastIndexOf(".");
    if (lastComma > lastDot) {
      // pt-BR format: 1.234,56
      intPart = s.slice(0, lastComma).replace(/\./g, "");
      fracPart = s.slice(lastComma + 1);
    } else {
      // en-US format: 1,234.56
      intPart = s.slice(0, lastDot).replace(/,/g, "");
      fracPart = s.slice(lastDot + 1);
    }
  } else if (s.includes(",")) {
    const parts = s.split(",");
    if (parts.length !== 2) return null;
    intPart = parts[0] ?? "";
    fracPart = parts[1] ?? "";
  } else if (s.includes(".")) {
    const parts = s.split(".");
    if (parts.length === 2 && (parts[1]?.length ?? 0) <= 2) {
      intPart = parts[0] ?? "";
      fracPart = parts[1] ?? "";
    } else {
      // Thousands separators: 1.000 or 1.000.000
      intPart = parts.join("");
      fracPart = "";
    }
  } else {
    intPart = s;
  }

  if (intPart === "") intPart = "0";
  if (!/^\d+$/.test(intPart)) return null;
  if (fracPart !== "" && (!/^\d+$/.test(fracPart) || fracPart.length > 2)) return null;

  const paddedFrac = fracPart.padEnd(2, "0");
  let cents = BigInt(intPart) * 100n + BigInt(paddedFrac);
  if (negative && cents > 0n) cents = -cents;

  if (!allowZero && cents === 0n) return null;
  if (cents > MAX_CENTS || cents < -MAX_CENTS) return null;

  return cents.toString();
}

/**
 * Format exact integer centavos to pt-BR BRL string ("R$ 1.234,56" / "-R$ 50,00") using BigInt.
 */
export function formatCentsBrl(
  raw: string | bigint | number | null | undefined,
  hideValues = false,
): string {
  if (hideValues) return "R$ •••••";
  const cents = parseCentsBigInt(raw);
  const neg = cents < 0n;
  const abs = neg ? -cents : cents;
  const reais = abs / 100n;
  const centavos = (abs % 100n).toString().padStart(2, "0");
  const reaisStr = reais.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return `${neg ? "-" : ""}R$ ${reaisStr},${centavos}`;
}

export function centsToInputValue(raw: string | null | undefined): string {
  if (!raw) return "";
  const cents = parseCentsBigInt(raw);
  const neg = cents < 0n;
  const abs = neg ? -cents : cents;
  const reais = abs / 100n;
  const centavos = (abs % 100n).toString().padStart(2, "0");
  return `${neg ? "-" : ""}${reais.toString()},${centavos}`;
}

/**
 * Exact Kotlin/Python parity installment splitting: remainder distributed to earliest installments.
 */
export function splitInstallmentsCents(totalCentsStr: string, count: number): string[] {
  if (count <= 0) return [];
  const total = parseCentsBigInt(totalCentsStr);
  const n = BigInt(count);
  const base = total / n;
  const rem = Number(total % n);
  return Array.from({ length: count }, (_, idx) => (base + (idx < rem ? 1n : 0n)).toString());
}

/**
 * Deterministically redistributes remaining balance across non-fixed installments.
 * Returns null if fixed amounts leave less than 1 cent per free installment (or mismatch when all fixed).
 */
export function redistributeInstallmentsCents(
  totalCentsStr: string,
  count: number,
  fixedByIndex: Record<number, string>,
): string[] | null {
  if (count < 1) return null;
  const total = parseCentsBigInt(totalCentsStr);
  if (total <= 0n || total > MAX_CENTS) return null;

  const fixedClean = new Map<number, bigint>();
  for (const [rawIdx, rawAmt] of Object.entries(fixedByIndex)) {
    const idx = Number.parseInt(rawIdx, 10);
    if (!Number.isInteger(idx) || idx < 0 || idx >= count) return null;
    const amt = parseCentsBigInt(rawAmt);
    if (amt <= 0n || amt > MAX_CENTS) return null;
    fixedClean.set(idx, amt);
  }

  const freeIndices: number[] = [];
  let fixedSum = 0n;
  for (let i = 0; i < count; i += 1) {
    const fixedAmt = fixedClean.get(i);
    if (fixedAmt !== undefined) {
      fixedSum += fixedAmt;
    } else {
      freeIndices.push(i);
    }
  }

  if (freeIndices.length === 0) {
    if (fixedSum !== total) return null;
    return Array.from({ length: count }, (_, i) => (fixedClean.get(i) ?? 0n).toString());
  }

  const remaining = total - fixedSum;
  if (remaining < BigInt(freeIndices.length)) {
    return null;
  }

  const freeAmounts = splitInstallmentsCents(remaining.toString(), freeIndices.length);
  const result = new Array<string>(count);
  for (const [idx, amt] of fixedClean.entries()) {
    result[idx] = amt.toString();
  }
  for (let k = 0; k < freeIndices.length; k += 1) {
    result[freeIndices[k]!] = freeAmounts[k]!;
  }
  return result;
}

export function isCustomInstallmentDistribution(totalCentsStr: string, amountsCents: string[]): boolean {
  if (amountsCents.length === 0) return false;
  const auto = splitInstallmentsCents(totalCentsStr, amountsCents.length);
  return amountsCents.some((amt, idx) => parseCentsBigInt(amt) !== parseCentsBigInt(auto[idx]));
}

/**
 * Exact Python/Kotlin parity proportional integer cent distribution (Hamilton largest-remainder).
 * Zero floating-point arithmetic (pure BigInt).
 * Tie-breaker: highest sequence first (furthest installment), then lexicographical id ascending.
 */
export function distributeProportionalCents(
  totalToDistributeCentsStr: string,
  items: Array<{ id: string; sequence: number; weightCents: string }>,
): Record<string, string> {
  const totalDist = parseCentsBigInt(totalToDistributeCentsStr);
  if (items.length === 0) return {};

  const ordered = [...items].sort((a, b) => a.sequence - b.sequence || a.id.localeCompare(b.id));
  let totalWeight = 0n;
  for (const item of ordered) {
    const w = parseCentsBigInt(item.weightCents);
    if (w <= 0n) throw new Error(`Peso inválido para item ${item.id}`);
    totalWeight += w;
  }
  if (totalDist < 0n || totalDist > totalWeight) {
    throw new Error("Valor a distribuir deve estar entre 0 e a soma dos pesos.");
  }
  if (totalDist === 0n) {
    const zeroMap: Record<string, string> = {};
    for (const item of ordered) zeroMap[item.id] = "0";
    return zeroMap;
  }

  const bases = new Map<string, bigint>();
  const remainders: Array<{ id: string; sequence: number; weight: bigint; rem: bigint }> = [];
  let allocatedSum = 0n;

  for (const item of ordered) {
    const weight = parseCentsBigInt(item.weightCents);
    const num = totalDist * weight;
    const base = num / totalWeight;
    const rem = num % totalWeight;
    bases.set(item.id, base);
    allocatedSum += base;
    remainders.push({ id: item.id, sequence: item.sequence, weight, rem });
  }

  let leftover = totalDist - allocatedSum;
  if (leftover > 0n) {
    remainders.sort((a, b) => {
      if (a.rem !== b.rem) return a.rem > b.rem ? -1 : 1;
      if (a.sequence !== b.sequence) return b.sequence - a.sequence;
      return a.id.localeCompare(b.id);
    });
    for (const r of remainders) {
      if (leftover <= 0n) break;
      const cur = bases.get(r.id) ?? 0n;
      if (cur < r.weight) {
        bases.set(r.id, cur + 1n);
        leftover -= 1n;
      }
    }
  }

  const out: Record<string, string> = {};
  for (const item of ordered) {
    out[item.id] = (bases.get(item.id) ?? 0n).toString();
  }
  return out;
}

export function compareYearMonths(a: string, b: string): number {
  return a.localeCompare(b);
}

export function colorHexToCss(colorHex: number): string {
  const rgb = (colorHex & 0xffffff).toString(16).padStart(6, "0");
  return `#${rgb}`;
}

export function cssToColorHex(css: string): number {
  const clean = css.replace("#", "").trim();
  const parsed = Number.parseInt(clean, 16);
  if (Number.isNaN(parsed)) return 0xff0d6e5b;
  return (0xff000000 | (parsed & 0xffffff)) >>> 0;
}

export function newClientUuid(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const tpl = "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx";
  return tpl.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function todayIsoLocal(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function currentYearMonth(): string {
  return todayIsoLocal().slice(0, 7);
}

export function shiftYearMonth(ym: string, deltaMonths: number): string {
  const [yStr, mStr] = ym.split("-");
  const y = Number.parseInt(yStr ?? "2026", 10);
  const m = Number.parseInt(mStr ?? "1", 10);
  const total = y * 12 + (m - 1) + deltaMonths;
  const ny = Math.floor(total / 12);
  const nm = ((total % 12) + 12) % 12 + 1;
  return `${String(ny).padStart(4, "0")}-${String(nm).padStart(2, "0")}`;
}

export function daysInYearMonth(ym: string): number {
  const [yStr, mStr] = ym.split("-");
  const year = Number.parseInt(yStr ?? "2026", 10);
  const month = Number.parseInt(mStr ?? "1", 10);
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

export function clampDayOfMonthIso(ym: string, configuredDay: number): string {
  const maxDay = daysInYearMonth(ym);
  const safeDay = Math.max(1, Math.min(Math.trunc(configuredDay), maxDay));
  return `${ym}-${String(safeDay).padStart(2, "0")}`;
}

export function computeCycleWindowIso(
  cycle: string,
  closingDay: number,
  dueDay: number,
): { closingDate: string; dueDate: string } {
  const closingDate = clampDayOfMonthIso(cycle, closingDay);
  const dueMonth = dueDay > closingDay ? cycle : shiftYearMonth(cycle, 1);
  const dueDate = clampDayOfMonthIso(dueMonth, dueDay);
  return { closingDate, dueDate };
}

export function formatDateBr(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parts = iso.slice(0, 10).split("-");
  if (parts.length !== 3) return iso;
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

export function formatYearMonthPt(ym: string): string {
  const [yStr, mStr] = ym.split("-");
  const months = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"];
  const idx = Number.parseInt(mStr ?? "1", 10) - 1;
  return `${months[idx] ?? mStr}/${yStr}`;
}

export const COLOR_SWATCHES = [
  "#0d6e5b",
  "#2563eb",
  "#7c3aed",
  "#db2777",
  "#ea580c",
  "#d97706",
  "#16a34a",
  "#0891b2",
  "#dc2626",
  "#475569",
];
