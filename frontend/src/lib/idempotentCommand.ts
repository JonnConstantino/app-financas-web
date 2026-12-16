import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "../api/client";
import { financeApi, type CommandExecutionResult, type ExpectedRevision } from "../api/financeApi";
import { newClientUuid } from "./money";

export type IdempotentChannelStatus =
  | "idle"
  | "submitting"
  | "unknown_outcome"
  | "conflict"
  | "business_rejected";

export interface FrozenCommandSubmission {
  scopeKey: string;
  command: string;
  commandVersion: 1;
  dependsOn: string[];
  expectedRevisions: ExpectedRevision[];
  payload: Record<string, unknown>;
  operationId: string;
  createdAt: string;
  label: string;
  hasFullPayload: boolean;
}

export interface IdempotentChannelEntry {
  status: IdempotentChannelStatus;
  frozen: FrozenCommandSubmission | null;
  errorCode: string | null;
  errorMessage: string | null;
  errorDetails: unknown;
  lastResult: CommandExecutionResult | null;
}

interface PendingOpStorageMeta {
  scopeKey: string;
  operationId: string;
  command: string;
  createdAt: string;
  label: string;
}

const STORAGE_PREFIX = "financas.pending_op.";

export const EMPTY_CHANNEL_ENTRY: IdempotentChannelEntry = {
  status: "idle",
  frozen: null,
  errorCode: null,
  errorMessage: null,
  errorDetails: null,
  lastResult: null,
};

function readSessionStorageMeta(scopeKey: string): PendingOpStorageMeta | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(`${STORAGE_PREFIX}${scopeKey}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<PendingOpStorageMeta>;
    if (!parsed.operationId || !parsed.command || !parsed.scopeKey) return null;
    return {
      scopeKey: parsed.scopeKey,
      operationId: parsed.operationId,
      command: parsed.command,
      createdAt: parsed.createdAt ?? new Date().toISOString(),
      label: parsed.label ?? parsed.command,
    };
  } catch {
    return null;
  }
}

function writeSessionStorageMeta(frozen: FrozenCommandSubmission): void {
  if (typeof window === "undefined") return;
  try {
    const meta: PendingOpStorageMeta = {
      scopeKey: frozen.scopeKey,
      operationId: frozen.operationId,
      command: frozen.command,
      createdAt: frozen.createdAt,
      label: frozen.label,
    };
    window.sessionStorage.setItem(`${STORAGE_PREFIX}${frozen.scopeKey}`, JSON.stringify(meta));
  } catch {
    // Ignore storage quota / private-browsing errors without breaking execution.
  }
}

function removeSessionStorageMeta(scopeKey: string): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(`${STORAGE_PREFIX}${scopeKey}`);
  } catch {
    // Ignore storage cleanup errors.
  }
}

function hydrateAllPendingFromStorage(): Record<string, IdempotentChannelEntry> {
  if (typeof window === "undefined") return {};
  const restored: Record<string, IdempotentChannelEntry> = {};
  try {
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const k = window.sessionStorage.key(i);
      if (!k || !k.startsWith(STORAGE_PREFIX)) continue;
      const scopeKey = k.slice(STORAGE_PREFIX.length);
      const meta = readSessionStorageMeta(scopeKey);
      if (!meta) continue;
      restored[scopeKey] = {
        status: "unknown_outcome",
        frozen: {
          scopeKey: meta.scopeKey,
          command: meta.command,
          commandVersion: 1,
          dependsOn: [],
          expectedRevisions: [],
          payload: {},
          operationId: meta.operationId,
          createdAt: meta.createdAt,
          label: meta.label,
          hasFullPayload: false,
        },
        errorCode: "PENDING_OPERATION_UNVERIFIED",
        errorMessage:
          "Há uma operação anterior pendente de confirmação após recarregar a página. Verifique o status no servidor antes de enviar outra.",
        errorDetails: null,
        lastResult: null,
      };
    }
  } catch {
    return {};
  }
  return restored;
}

export interface ClassifiedError {
  outcome: "conflict" | "business_rejected" | "unknown_outcome";
  code: string;
  message: string;
  details: unknown;
}

export function classifySubmissionError(err: unknown): ClassifiedError {
  if (err instanceof ApiError) {
    if (err.code === "REVISION_CONFLICT") {
      return {
        outcome: "conflict",
        code: err.code,
        message:
          err.message ||
          "Os dados foram alterados em outro dispositivo ou aba. Os valores serão atualizados para nova confirmação.",
        details: err.details,
      };
    }
    if (err.status === 401 || err.code === "UNAUTHORIZED" || err.code === "SESSION_EXPIRED") {
      return {
        outcome: "unknown_outcome",
        code: err.code || "UNAUTHORIZED",
        message:
          "Sessão expirada ou não autenticada ao confirmar a operação. Faça login novamente e verifique o status antes de reenviar.",
        details: err.details,
      };
    }
    if (
      err.status === 0 ||
      err.status === 408 ||
      err.status === 429 ||
      err.status >= 500 ||
      err.code === "NETWORK_UNAVAILABLE" ||
      err.code === "INVALID_RESPONSE" ||
      err.code === "HTTP_409"
    ) {
      return {
        outcome: "unknown_outcome",
        code: err.code || `HTTP_${err.status}`,
        message:
          err.message ||
          "Não foi possível confirmar se a operação foi concluída no servidor. Verifique o status ou reenvie exatamente a mesma operação.",
        details: err.details,
      };
    }
    if (
      err.status === 400 ||
      err.status === 403 ||
      err.status === 404 ||
      err.status === 422 ||
      err.status === 409
    ) {
      return {
        outcome: "business_rejected",
        code: err.code || `HTTP_${err.status}`,
        message: err.message || "Operação rejeitada pelas regras financeiras.",
        details: err.details,
      };
    }
    return {
      outcome: "unknown_outcome",
      code: err.code || `HTTP_${err.status}`,
      message: err.message || "Resultado indeterminado ao enviar operação.",
      details: err.details,
    };
  }

  return {
    outcome: "unknown_outcome",
    code: "UNKNOWN_CLIENT_ERROR",
    message:
      err instanceof Error
        ? err.message
        : "Falha inesperada de comunicação. Verifique o status da operação antes de reenviar.",
    details: null,
  };
}

function deepClone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export interface SubmitCommandParams {
  scopeKey: string;
  command: string;
  payload: Record<string, unknown>;
  expectedRevisions: ExpectedRevision[];
  label: string;
  operationId?: string;
}

export function useIdempotentCommandRegistry(options?: {
  onApplied?: (result: CommandExecutionResult, frozen: FrozenCommandSubmission) => Promise<void> | void;
  onConflict?: (scopeKey: string, code: string, message: string) => Promise<void> | void;
}) {
  const [entries, setEntries] = useState<Record<string, IdempotentChannelEntry>>(() =>
    hydrateAllPendingFromStorage(),
  );
  const entriesRef = useRef<Record<string, IdempotentChannelEntry>>(entries);
  const inFlightRef = useRef<Set<string>>(new Set());

  const optionsRef = useRef(options);
  useEffect(() => {
    optionsRef.current = options;
  }, [options]);

  const setScopeEntry = useCallback((scopeKey: string, next: IdempotentChannelEntry) => {
    entriesRef.current = { ...entriesRef.current, [scopeKey]: next };
    setEntries((prev) => ({ ...prev, [scopeKey]: next }));
  }, []);

  const getEntry = useCallback(
    (scopeKey: string): IdempotentChannelEntry => {
      return entries[scopeKey] ?? entriesRef.current[scopeKey] ?? EMPTY_CHANNEL_ENTRY;
    },
    [entries],
  );

  const handleServerResult = useCallback(
    async (
      frozen: FrozenCommandSubmission,
      result: CommandExecutionResult,
    ): Promise<"applied" | "conflict" | "business_rejected"> => {
      if (result.status === "applied") {
        removeSessionStorageMeta(frozen.scopeKey);
        setScopeEntry(frozen.scopeKey, {
          status: "idle",
          frozen: null,
          errorCode: null,
          errorMessage: null,
          errorDetails: null,
          lastResult: result,
        });
        await optionsRef.current?.onApplied?.(result, frozen);
        return "applied";
      }

      if (result.status === "conflict") {
        removeSessionStorageMeta(frozen.scopeKey);
        const msg =
          result.error?.message ||
          "Conflito de revisão detectado. Os dados foram atualizados e é necessário revisar antes de confirmar novamente.";
        const code = result.error?.code || "REVISION_CONFLICT";
        setScopeEntry(frozen.scopeKey, {
          status: "conflict",
          frozen: null,
          errorCode: code,
          errorMessage: msg,
          errorDetails: result.error?.details ?? result.currentStates,
          lastResult: result,
        });
        await optionsRef.current?.onConflict?.(frozen.scopeKey, code, msg);
        return "conflict";
      }

      // rejected or dependency_failed -> definitive business rejection
      removeSessionStorageMeta(frozen.scopeKey);
      setScopeEntry(frozen.scopeKey, {
        status: "business_rejected",
        frozen: null,
        errorCode: result.error?.code || "OPERATION_REJECTED",
        errorMessage: result.error?.message || "A operação foi rejeitada pelo servidor.",
        errorDetails: result.error?.details ?? null,
        lastResult: result,
      });
      return "business_rejected";
    },
    [setScopeEntry],
  );

  const dispatchFrozen = useCallback(
    async (
      frozen: FrozenCommandSubmission,
    ): Promise<"applied" | "conflict" | "business_rejected" | "unknown_outcome" | "blocked"> => {
      if (inFlightRef.current.has(frozen.scopeKey)) return "blocked";
      inFlightRef.current.add(frozen.scopeKey);
      writeSessionStorageMeta(frozen);
      setScopeEntry(frozen.scopeKey, {
        status: "submitting",
        frozen,
        errorCode: null,
        errorMessage: null,
        errorDetails: null,
        lastResult: null,
      });

      try {
        const result = await financeApi.executeCommand(
          frozen.command,
          frozen.payload,
          frozen.expectedRevisions,
          frozen.operationId,
        );
        return await handleServerResult(frozen, result);
      } catch (err) {
        const classified = classifySubmissionError(err);
        if (classified.outcome === "unknown_outcome") {
          setScopeEntry(frozen.scopeKey, {
            status: "unknown_outcome",
            frozen,
            errorCode: classified.code,
            errorMessage: classified.message,
            errorDetails: classified.details,
            lastResult: null,
          });
          return "unknown_outcome";
        } else if (classified.outcome === "conflict") {
          removeSessionStorageMeta(frozen.scopeKey);
          setScopeEntry(frozen.scopeKey, {
            status: "conflict",
            frozen: null,
            errorCode: classified.code,
            errorMessage: classified.message,
            errorDetails: classified.details,
            lastResult: null,
          });
          await optionsRef.current?.onConflict?.(frozen.scopeKey, classified.code, classified.message);
          return "conflict";
        } else {
          removeSessionStorageMeta(frozen.scopeKey);
          setScopeEntry(frozen.scopeKey, {
            status: "business_rejected",
            frozen: null,
            errorCode: classified.code,
            errorMessage: classified.message,
            errorDetails: classified.details,
            lastResult: null,
          });
          return "business_rejected";
        }
      } finally {
        inFlightRef.current.delete(frozen.scopeKey);
      }
    },
    [handleServerResult, setScopeEntry],
  );

  const submitNew = useCallback(
    async (
      params: SubmitCommandParams,
    ): Promise<"applied" | "conflict" | "business_rejected" | "unknown_outcome" | "blocked"> => {
      const existing = entriesRef.current[params.scopeKey] ?? EMPTY_CHANNEL_ENTRY;
      if (
        inFlightRef.current.has(params.scopeKey) ||
        existing.status === "submitting" ||
        existing.status === "unknown_outcome"
      ) {
        return "blocked";
      }

      const frozen: FrozenCommandSubmission = {
        scopeKey: params.scopeKey,
        command: params.command,
        commandVersion: 1,
        dependsOn: [],
        expectedRevisions: deepClone(params.expectedRevisions),
        payload: deepClone(params.payload),
        operationId: params.operationId ?? newClientUuid(),
        createdAt: new Date().toISOString(),
        label: params.label,
        hasFullPayload: true,
      };
      return await dispatchFrozen(frozen);
    },
    [dispatchFrozen],
  );

  const verifyOrRetry = useCallback(
    async (
      scopeKey: string,
    ): Promise<"applied" | "conflict" | "business_rejected" | "unknown_outcome" | "blocked"> => {
      const current = entriesRef.current[scopeKey];
      if (!current?.frozen || inFlightRef.current.has(scopeKey)) return "blocked";
      const frozen = current.frozen;
      inFlightRef.current.add(scopeKey);
      setScopeEntry(scopeKey, {
        ...current,
        status: "submitting",
      });

      let shouldReplaySameEnvelope = false;
      try {
        const persisted = await financeApi.getCommandOperation(frozen.operationId);
        return await handleServerResult(frozen, persisted);
      } catch (err) {
        if (err instanceof ApiError && (err.status === 404 || err.code === "OPERATION_NOT_FOUND")) {
          if (frozen.hasFullPayload) {
            shouldReplaySameEnvelope = true;
          } else {
            removeSessionStorageMeta(scopeKey);
            setScopeEntry(scopeKey, {
              status: "business_rejected",
              frozen: null,
              errorCode: "PENDING_OPERATION_NOT_PERSISTED",
              errorMessage:
                "A operação pendente não chegou a ser persistida no servidor. Revise os dados e envie novamente.",
              errorDetails: null,
              lastResult: null,
            });
            return "business_rejected";
          }
        } else {
          const classified = classifySubmissionError(err);
          setScopeEntry(scopeKey, {
            status: "unknown_outcome",
            frozen,
            errorCode: classified.code,
            errorMessage: classified.message,
            errorDetails: classified.details,
            lastResult: null,
          });
          return "unknown_outcome";
        }
      } finally {
        inFlightRef.current.delete(scopeKey);
      }

      if (shouldReplaySameEnvelope) {
        return await dispatchFrozen(frozen);
      }
      return "unknown_outcome";
    },
    [dispatchFrozen, handleServerResult, setScopeEntry],
  );

  const dismissFeedback = useCallback(
    (scopeKey: string) => {
      const current = entriesRef.current[scopeKey];
      if (!current) return;
      // Never dismiss an unverified unknown_outcome silently while a frozen operation exists
      if (current.status === "submitting" || current.status === "unknown_outcome") return;
      setScopeEntry(scopeKey, EMPTY_CHANNEL_ENTRY);
    },
    [setScopeEntry],
  );

  return {
    entries,
    getEntry,
    submitNew,
    verifyOrRetry,
    dismissFeedback,
  };
}
