import { describe, expect, it } from "vitest";
import anticipationFixture from "../../../contracts/fixtures/installment_anticipation_v1.json";

import {
  centsToInputValue,
  computeCycleWindowIso,
  distributeProportionalCents,
  formatCentsBrl,
  isCustomInstallmentDistribution,
  parseBrlToCentsString,
  redistributeInstallmentsCents,
  shiftYearMonth,
  splitInstallmentsCents,
} from "../lib/money";

describe("money utilities (BigInt exact cents parity)", () => {
  it("parses Brazilian and standard currency inputs without floating point errors", () => {
    expect(parseBrlToCentsString("1.234,56")).toBe("123456");
    expect(parseBrlToCentsString("R$ 99,9")).toBe("9990");
    expect(parseBrlToCentsString("100")).toBe("10000");
    expect(parseBrlToCentsString("1234.56")).toBe("123456");
    expect(parseBrlToCentsString("1.000.000")).toBe("100000000");
    expect(parseBrlToCentsString("-50,25", { allowNegative: true })).toBe("-5025");
    expect(parseBrlToCentsString("-50,25", { allowNegative: false })).toBeNull();
    expect(parseBrlToCentsString("0,00", { allowZero: false })).toBeNull();
    expect(parseBrlToCentsString("9999999999,99")).toBeNull(); // exceeds MAX_CENTS
    expect(parseBrlToCentsString("abc")).toBeNull();
  });

  it("formats BRL exactly and respects hideValues mask", () => {
    expect(formatCentsBrl("123456")).toBe("R$ 1.234,56");
    expect(formatCentsBrl("-5005")).toBe("-R$ 50,05");
    expect(formatCentsBrl("0")).toBe("R$ 0,00");
    expect(formatCentsBrl("99999999999")).toBe("R$ 999.999.999,99");
    expect(formatCentsBrl("123456", true)).toBe("R$ •••••");
    expect(centsToInputValue("12345")).toBe("123,45");
  });

  it("splits installments deterministically matching Kotlin/Python remainder rules", () => {
    expect(splitInstallmentsCents("10000", 3)).toEqual(["3334", "3333", "3333"]);
    expect(splitInstallmentsCents("20001", 2)).toEqual(["10001", "10000"]);
    expect(splitInstallmentsCents("100", 4)).toEqual(["25", "25", "25", "25"]);
  });

  it("shifts YearMonth safely across year boundaries", () => {
    expect(shiftYearMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftYearMonth("2026-01", -1)).toBe("2025-12");
  });

  it("redistributes remaining balance deterministically and detects custom distributions", () => {
    const custom21 = ["19630", ...Array.from({ length: 20 }, () => "19613")];
    expect(redistributeInstallmentsCents("411890", 21, { 0: "19630" })).toEqual(custom21);
    expect(isCustomInstallmentDistribution("411890", custom21)).toBe(true);
    expect(isCustomInstallmentDistribution("411890", splitInstallmentsCents("411890", 21))).toBe(false);

    expect(redistributeInstallmentsCents("30002", 5, { 0: "10000", 2: "5000" })).toEqual([
      "10000",
      "5001",
      "5000",
      "5001",
      "5000",
    ]);
    expect(redistributeInstallmentsCents("100", 3, { 0: "99" })).toBeNull();
  });

  it("distributes anticipation discounts/payments proportionally matching shared Android/Python fixtures", () => {
    for (const c of anticipationFixture.proportionalDistributionCases) {
      const got = distributeProportionalCents(c.totalToDistributeCents, c.items);
      expect(got).toEqual(c.expectedById);
      const sum = Object.values(got).reduce((acc, v) => acc + BigInt(v), 0n);
      expect(sum.toString()).toBe(c.totalToDistributeCents);
    }
  });

  it("computes cycle windows matching backend/Android leap-year, clamping, and year rollover rules", () => {
    expect(computeCycleWindowIso("2026-02", 31, 5)).toEqual({
      closingDate: "2026-02-28",
      dueDate: "2026-03-05",
    });
    expect(computeCycleWindowIso("2024-02", 31, 31)).toEqual({
      closingDate: "2024-02-29",
      dueDate: "2024-03-31",
    });
    expect(computeCycleWindowIso("2026-12", 15, 10)).toEqual({
      closingDate: "2026-12-15",
      dueDate: "2027-01-10",
    });
    expect(computeCycleWindowIso("2026-12", 10, 20)).toEqual({
      closingDate: "2026-12-10",
      dueDate: "2026-12-20",
    });
  });
});
