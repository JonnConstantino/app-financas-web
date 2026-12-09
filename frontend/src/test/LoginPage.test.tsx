import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { api } from "../api/endpoints";
import { LoginPage } from "../features/auth/LoginPage";

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("LoginPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows secure CLI initialization instructions when owner is not initialized", () => {
    renderWithQuery(<LoginPage ownerInitialized={false} />);
    expect(screen.getByText(/Proprietário inicial ainda não configurado/i)).toBeInTheDocument();
    expect(screen.getByText(/init-owner/i)).toBeInTheDocument();
  });

  it("preserves username and shows server error message on failed login", async () => {
    vi.spyOn(api, "login").mockRejectedValue(
      new ApiError(401, {
        code: "INVALID_CREDENTIALS",
        message: "Usuário ou senha inválidos.",
        details: null,
        requestId: "req_1",
      }),
    );

    const user = userEvent.setup();
    renderWithQuery(<LoginPage ownerInitialized={true} />);

    await user.type(screen.getByLabelText("Usuário"), "jhonatan");
    await user.type(screen.getByLabelText("Senha"), "senha-errada");
    await user.click(screen.getByRole("button", { name: /Entrar/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Usuário ou senha inválidos.");
    expect(screen.getByLabelText("Usuário")).toHaveValue("jhonatan");
  });
});
