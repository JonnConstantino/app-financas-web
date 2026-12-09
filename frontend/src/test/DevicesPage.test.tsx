import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "../api/endpoints";
import { DevicesPage } from "../features/devices/DevicesPage";

function renderDevices() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DevicesPage />
    </QueryClientProvider>,
  );
}

describe("DevicesPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("generates a single-use pairing code and renders paired devices with revocation confirmation", async () => {
    vi.spyOn(api, "listDevices").mockResolvedValue({
      items: [
        {
          id: "11111111-1111-4111-8111-111111111111",
          name: "Moto G84 5G",
          platform: "android",
          protocolVersion: 1,
          status: "active",
          pairedAt: "2026-12-09T10:00:00Z",
          lastSeenAt: "2026-12-09T11:00:00Z",
          lastSyncAt: null,
          lastCursor: null,
          revokedAt: null,
        },
      ],
    });
    vi.spyOn(api, "listPairingCodes").mockResolvedValue({ items: [] });
    vi.spyOn(api, "createPairingCode").mockResolvedValue({
      id: "code-1",
      code: "ABCD-EFGH-2345",
      label: "Tablet",
      createdAt: "2026-12-09T12:00:00Z",
      expiresAt: "2026-12-09T12:05:00Z",
    });

    const user = userEvent.setup();
    renderDevices();

    expect(await screen.findByText("Moto G84 5G")).toBeInTheDocument();

    await user.type(screen.getByLabelText(/Identificação opcional/i), "Tablet");
    await user.click(screen.getByRole("button", { name: /Gerar código/i }));

    expect(await screen.findByText("ABCD-EFGH-2345")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Revogar/i }));
    expect(await screen.findByRole("dialog")).toHaveTextContent(/Revogar acesso de Moto G84 5G/i);
  });
});
