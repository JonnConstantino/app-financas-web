import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiFetch, setCsrfToken } from "../api/client";

describe("apiFetch", () => {
  afterEach(() => {
    setCsrfToken(null);
    vi.restoreAllMocks();
  });

  it("attaches X-CSRF-Token and credentials include on unsafe methods", async () => {
    setCsrfToken("csrf-secret-token");
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await apiFetch<{ ok: boolean }>("/api/v1/auth/logout", { method: "POST" });
    expect(result).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [, options] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(options.credentials).toBe("include");
    const headers = options.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBe("csrf-secret-token");
  });

  it("parses structured contract errors into ApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            code: "INVALID_CREDENTIALS",
            message: "Usuário ou senha inválidos.",
            details: null,
            requestId: "req_abc123",
          }),
          { status: 401, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    await expect(apiFetch("/api/v1/auth/login", { method: "POST", body: "{}" })).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
      code: "INVALID_CREDENTIALS",
      requestId: "req_abc123",
    });
  });

  it("surfaces actionable offline error when network fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(apiFetch("/api/v1/health")).rejects.toBeInstanceOf(ApiError);
  });
});
