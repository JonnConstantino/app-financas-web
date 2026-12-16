export interface StructuredErrorBody {
  code: string;
  message: string;
  details: unknown;
  requestId: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string;

  constructor(status: number, body: StructuredErrorBody) {
    super(body.message);
    this.name = "ApiError";
    this.status = status;
    this.code = body.code;
    this.details = body.details;
    this.requestId = body.requestId;
  }
}

let inMemoryCsrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export function getCsrfToken(): string | null {
  if (inMemoryCsrfToken) return inMemoryCsrfToken;
  if (typeof document === "undefined") return null;
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("financas_csrf="));
  if (!match) return null;
  return decodeURIComponent(match.slice("financas_csrf=".length));
}

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);

  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (UNSAFE_METHODS.has(method)) {
    const csrf = getCsrfToken();
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      method,
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiError(0, {
      code: "NETWORK_UNAVAILABLE",
      message: "Servidor local indisponível. Verifique a conexão na rede doméstica e tente novamente.",
      details: null,
      requestId: "client_network_error",
    });
  }

  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  let parsed: unknown = null;
  if (isJson) {
    try {
      parsed = (await response.json()) as unknown;
    } catch {
      throw new ApiError(response.status, {
        code: "INVALID_RESPONSE",
        message: "Resposta inválida recebida do servidor.",
        details: null,
        requestId: response.headers.get("X-Request-Id") ?? "unknown",
      });
    }
  } else if (response.ok && response.status !== 204) {
    throw new ApiError(response.status, {
      code: "INVALID_RESPONSE",
      message: "Resposta inesperada recebida do servidor.",
      details: null,
      requestId: response.headers.get("X-Request-Id") ?? "unknown",
    });
  }

  if (!response.ok) {
    if (
      parsed &&
      typeof parsed === "object" &&
      "code" in parsed &&
      "message" in parsed &&
      "requestId" in parsed
    ) {
      throw new ApiError(response.status, parsed as StructuredErrorBody);
    }
    throw new ApiError(response.status, {
      code: `HTTP_${response.status}`,
      message: "Falha ao processar a requisição no servidor.",
      details: null,
      requestId: response.headers.get("X-Request-Id") ?? "unknown",
    });
  }

  return parsed as T;
}

export async function apiFetchBlob(
  path: string,
  init: RequestInit = {},
): Promise<{ blob: Blob; filename: string | null }> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);

  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (UNSAFE_METHODS.has(method)) {
    const csrf = getCsrfToken();
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      method,
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiError(0, {
      code: "NETWORK_UNAVAILABLE",
      message: "Servidor local indisponível. Verifique a conexão na rede doméstica e tente novamente.",
      details: null,
      requestId: "client_network_error",
    });
  }

  if (!response.ok) {
    const contentType = response.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      let parsed: unknown = null;
      try {
        parsed = (await response.json()) as unknown;
      } catch {
        throw new ApiError(response.status, {
          code: "INVALID_RESPONSE",
          message: "Resposta inválida recebida do servidor.",
          details: null,
          requestId: response.headers.get("X-Request-Id") ?? "unknown",
        });
      }
      if (parsed && typeof parsed === "object" && "code" in parsed && "message" in parsed && "requestId" in parsed) {
        throw new ApiError(response.status, parsed as StructuredErrorBody);
      }
    }
    throw new ApiError(response.status, {
      code: `HTTP_${response.status}`,
      message: "Falha ao baixar arquivo do servidor.",
      details: null,
      requestId: response.headers.get("X-Request-Id") ?? "unknown",
    });
  }

  const disp = response.headers.get("content-disposition") ?? "";
  const match = disp.match(/filename="?([^";]+)"?/i);
  const blob = await response.blob();
  return { blob, filename: match?.[1] ?? null };
}
