import { apiFetch, setCsrfToken } from "./client";

export interface HealthResponse {
  service: "financas";
  protocolVersion: 1;
}

export interface OwnerProfile {
  id: string;
  username: string;
  displayName: string;
  financialTimezone: string;
  createdAt: string;
  updatedAt: string;
}

export interface DatasetSummary {
  datasetId: string;
  epoch: string;
  protocolVersion: number;
  schemaVersion: number;
  initialized: boolean;
  currentCursor: string;
}

export interface SessionStatusResponse {
  authenticated: boolean;
  ownerInitialized: boolean;
  csrfToken: string | null;
  owner: OwnerProfile | null;
  dataset: DatasetSummary | null;
}

export interface PairingCodeCreated {
  id: string;
  code: string;
  label: string | null;
  expiresAt: string;
  createdAt: string;
}

export interface PairingCodeSummary {
  id: string;
  label: string | null;
  status: "active" | "consumed" | "revoked" | "expired";
  expiresAt: string;
  createdAt: string;
  consumedAt: string | null;
}

export interface DeviceSummary {
  id: string;
  name: string;
  platform: string;
  protocolVersion: number;
  status: "active" | "revoked";
  pairedAt: string;
  lastSeenAt: string | null;
  lastSyncAt: string | null;
  lastCursor: string | null;
  revokedAt: string | null;
}

export const api = {
  getHealth: () => apiFetch<HealthResponse>("/api/v1/health"),

  getSession: async () => {
    const res = await apiFetch<SessionStatusResponse>("/api/v1/auth/session");
    setCsrfToken(res.csrfToken);
    return res;
  },

  login: async (username: string, password: string) => {
    const res = await apiFetch<SessionStatusResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    setCsrfToken(res.csrfToken);
    return res;
  },

  logout: async () => {
    await apiFetch<{ ok: boolean }>("/api/v1/auth/logout", { method: "POST" });
    setCsrfToken(null);
  },

  logoutAll: async () => {
    await apiFetch<{ ok: boolean; revokedSessions: number }>("/api/v1/auth/logout-all", {
      method: "POST",
    });
    setCsrfToken(null);
  },

  changePassword: (currentPassword: string, newPassword: string) =>
    apiFetch<{ ok: boolean }>("/api/v1/auth/password", {
      method: "POST",
      body: JSON.stringify({ currentPassword, newPassword }),
    }),

  updateProfile: (payload: { displayName?: string; financialTimezone?: string }) =>
    apiFetch<OwnerProfile>("/api/v1/auth/profile", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listPairingCodes: () => apiFetch<{ items: PairingCodeSummary[] }>("/api/v1/devices/pairing-codes"),

  createPairingCode: (payload: { label?: string | null; ttlSeconds?: number }) =>
    apiFetch<PairingCodeCreated>("/api/v1/devices/pairing-codes", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  revokePairingCode: (codeId: string) =>
    apiFetch<PairingCodeSummary>(`/api/v1/devices/pairing-codes/${codeId}`, {
      method: "DELETE",
    }),

  listDevices: () => apiFetch<{ items: DeviceSummary[] }>("/api/v1/devices"),

  revokeDevice: (deviceId: string) =>
    apiFetch<DeviceSummary>(`/api/v1/devices/${deviceId}/revoke`, {
      method: "POST",
    }),
};
