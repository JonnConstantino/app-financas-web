import { expect, test } from "@playwright/test";

const OWNER_USER = process.env.E2E_USERNAME ?? "e2e_owner";
const OWNER_PASS = process.env.E2E_PASSWORD ?? "E2eSuperSecurePassword2026!";

test.describe("Finanças Web P0 — Fluxo completo end-to-end contra API + PostgreSQL 16 + Caddy", () => {
  test("login, contas, transferências, categorias, lançamentos, cartões/estorno, empréstimo/quitação, recorrência, planejamento, calendário, relatórios/XLSX, backup e dispositivos", async ({
    page,
  }) => {
    // 1. Login real
    await page.goto("/");
    await expect(page.getByRole("heading", { name: /Meu App de Finanças/i })).toBeVisible();
    await page.getByLabel("Usuário").fill(OWNER_USER);
    await page.getByLabel("Senha").fill(OWNER_PASS);
    await page.getByRole("button", { name: "Entrar" }).click();

    await expect(page.getByRole("heading", { name: "Resumo Financeiro" })).toBeVisible();
    await expect(page.getByText("Servidor local online")).toBeVisible();

    // 2. Criar 2 contas (Nubank BANK R$ 2.000,00 + Carteira CASH R$ 0,00) e 1 transferência (R$ 200,00)
    await page.getByRole("link", { name: "Contas e Transferências" }).click();
    await expect(page.getByRole("heading", { name: "Contas e Transferências" })).toBeVisible();

    await page.getByRole("button", { name: "Nova conta" }).click();
    await page.getByLabel("Nome da conta").fill("Nubank");
    await page.getByLabel("Tipo").selectOption("BANK");
    await page.getByLabel("Data do saldo inicial").fill("2026-01-01");
    await page.getByLabel("Saldo inicial (R$)").fill("2000,00");
    await page.getByRole("button", { name: "Salvar conta" }).click();
    await expect(page.getByText("Nubank")).toBeVisible();

    await page.getByRole("button", { name: "Nova conta" }).click();
    await page.getByLabel("Nome da conta").fill("Carteira");
    await page.getByLabel("Tipo").selectOption("CASH");
    await page.getByLabel("Data do saldo inicial").fill("2026-01-01");
    await page.getByLabel("Saldo inicial (R$)").fill("0,00");
    await page.getByRole("button", { name: "Salvar conta" }).click();
    await expect(page.getByText("Carteira")).toBeVisible();

    await page.getByRole("button", { name: "Nova transferência" }).click();
    await page.getByLabel("Valor (R$)").fill("200,00");
    await page.getByRole("button", { name: "Registrar transferência" }).click();
    await expect(page.getByText(/Operação gravada no servidor/)).toBeVisible();

    // 3. Criar categorias (Mercado - Despesa, Salário - Receita)
    await page.getByRole("link", { name: "Categorias" }).click();
    await page.getByRole("button", { name: "Nova categoria" }).click();
    await page.getByLabel("Nome").fill("Mercado");
    await page.getByRole("button", { name: "Salvar categoria" }).click();
    await expect(page.getByText("Mercado")).toBeVisible();

    await page.getByRole("tab", { name: /Receitas/i }).click();
    await page.getByRole("button", { name: "Nova categoria" }).click();
    await page.getByLabel("Nome").fill("Salário");
    await page.getByRole("button", { name: "Salvar categoria" }).click();
    await expect(page.getByText("Salário")).toBeVisible();

    // 4. Criar despesa direta (R$ 150,00) em Lançamentos
    await page.getByRole("link", { name: "Lançamentos" }).click();
    await page.getByRole("button", { name: "Novo lançamento" }).click();
    await page.getByLabel("Descrição").fill("Supermercado Semana");
    await page.getByLabel("Valor (R$)").fill("150,00");
    await page.getByRole("button", { name: "Salvar lançamento" }).click();
    await expect(page.getByText("Supermercado Semana")).toBeVisible();

    // 5. Cartão de crédito + compra 2x (R$ 200,01) + pagamento parcial (R$ 60,00) + estorno (R$ 30,00)
    await page.getByRole("link", { name: "Cartões e Faturas" }).click();
    await page.getByRole("button", { name: "Novo cartão" }).click();
    await page.getByLabel("Nome do cartão").fill("Platinum E2E");
    await page.getByLabel("Limite (R$)").fill("5000,00");
    await page.getByRole("button", { name: "Salvar cartão" }).click();
    await expect(page.getByText("Platinum E2E")).toBeVisible();

    await page.getByRole("button", { name: "Nova compra no cartão" }).click();
    await page.getByLabel("Descrição").fill("Monitor 4K");
    await page.getByLabel("Total (R$)").fill("200,01");
    await page.getByLabel("Parcelas", { exact: true }).fill("2");
    await expect(page.getByText("R$ 100,01")).toBeVisible();
    await expect(page.getByText("R$ 100,00")).toBeVisible();
    await page.getByRole("button", { name: "Registrar compra" }).click();
    await expect(page.getByText("Monitor 4K").first()).toBeVisible();

    await page.getByRole("button", { name: "Pagar fatura" }).first().click();
    await page.getByLabel("Valor do pagamento (R$)").fill("60,00");
    await page.getByRole("button", { name: "Confirmar pagamento" }).click();
    await expect(page.getByText(/Operação de cartão registrada/)).toBeVisible();

    await page.getByRole("button", { name: "Estornar" }).first().click();
    await page.getByLabel("Valor do estorno (R$)").fill("30,00");
    await page.getByRole("button", { name: "Registrar estorno" }).click();
    await expect(page.getByText("R$ 10,01").first()).toBeVisible();

    // 6. Empréstimo + quitação antecipada com desconto
    await page.getByRole("link", { name: "Empréstimos" }).click();
    await page.getByRole("button", { name: "Novo empréstimo" }).click();
    await page.getByLabel("Instituição / Credor").fill("Banco E2E");
    await page.getByLabel("Nome do contrato").fill("Crédito Pessoal");
    await page.getByLabel("Valor liberado / Principal (R$)").fill("1000,00");
    await page.getByLabel("Total contratado (soma das parcelas, R$)").fill("1200,00");
    await page.getByLabel("Parcelas", { exact: true }).fill("2");
    await page.getByRole("button", { name: "Criar empréstimo" }).click();
    await expect(page.getByText("Crédito Pessoal")).toBeVisible();

    await page.getByRole("button", { name: "Quitar antecipado" }).click();
    await page.getByLabel("Valor efetivamente pago (R$)").fill("1050,00");
    await page.getByRole("button", { name: "Quitar empréstimo" }).click();
    await expect(page.getByText("Quitado")).toBeVisible();

    // 7. Recorrência + gerar ocorrências + confirmar
    await page.getByRole("link", { name: "Recorrências" }).click();
    await page.getByRole("button", { name: "Nova recorrência" }).click();
    await page.getByLabel("Descrição").fill("Internet Fibra");
    await page.getByLabel("Valor previsto (R$)").fill("100,00");
    await page.getByRole("button", { name: "Salvar recorrência" }).click();
    await page.getByRole("tab", { name: /Regras/i }).click();
    await page.getByRole("button", { name: "Gerar próximas 3" }).click();
    await page.getByRole("tab", { name: /Ocorrências/i }).click();
    await page.getByRole("button", { name: "Confirmar" }).first().click();
    await page.getByRole("button", { name: "Confirmar e lançar" }).click();
    await expect(page.getByText("Confirmada")).toBeVisible();

    // 8. Planejamento: Orçamento + Projeção + Meta + Reserva
    await page.getByRole("link", { name: "Orçamentos, Metas e Projeção" }).click();
    await page.getByRole("button", { name: "Definir orçamento" }).click();
    await page.getByLabel("Limite mensal (R$)").fill("500,00");
    await page.getByRole("button", { name: "Salvar orçamento" }).click();
    await expect(page.getByRole("heading", { name: "Mercado" })).toBeVisible();

    await page.getByRole("tab", { name: "Projeção de Caixa" }).click();
    await expect(page.getByText(/Curva de projeção de saldo/i)).toBeVisible();

    await page.getByRole("tab", { name: "Metas e Reservas" }).click();
    await page.getByRole("button", { name: "Nova meta" }).click();
    await page.getByLabel("Nome da meta").fill("Viagem");
    await page.getByLabel("Valor objetivo (R$)").fill("1000,00");
    await page.getByRole("button", { name: "Criar meta" }).click();
    await page.getByRole("button", { name: "Reservar" }).click();
    await page.getByLabel("Valor (R$)").fill("100,00");
    await page.getByRole("button", { name: "Confirmar" }).click();
    await expect(page.getByText("10%")).toBeVisible();

    // 9. Calendário
    await page.getByRole("link", { name: "Calendário" }).click();
    await expect(page.getByRole("heading", { name: "Calendário Financeiro" })).toBeVisible();

    // 10. Relatórios + Exportação XLSX real
    await page.getByRole("link", { name: "Relatórios e Exportação" }).click();
    const [xlsxDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "XLSX Completo (20 abas)" }).click(),
    ]);
    expect(xlsxDownload.suggestedFilename()).toMatch(/\.xlsx$/);

    // 11. Backup criptografado + Dispositivos + Configurações/Tema escuro
    await page.getByRole("link", { name: "Backup e Conflitos" }).click();
    await page.getByLabel(/Senha de criptografia/i).fill("BackupE2eSenha123!");
    const [bkDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Baixar arquivo de backup" }).click(),
    ]);
    expect(bkDownload.suggestedFilename()).toMatch(/\.json$/);

    await page.getByRole("link", { name: "Dispositivos e Pareamento" }).click();
    await page.getByRole("button", { name: "Gerar código" }).click();
    await expect(page.getByText(/Código temporário de uso único/i)).toBeVisible();

    await page.getByRole("link", { name: "Configurações" }).click();
    await expect(page.getByText("Preferências de lembretes")).toBeVisible();

    // Alternar tema (system -> light -> dark) e verificar classe dark no html
    const themeBtn = page.getByRole("button", { name: /Alterar tema/i });
    await themeBtn.click();
    await themeBtn.click();
    await expect(page.locator("html")).toHaveClass(/dark/);

    // 12. Voltar ao Resumo e validar saldo consolidado exato:
    // 2000,00 (opening) - 150,00 (mercado) - 60,00 (fatura) + 1000,00 (loan) - 1050,00 (quitação) - 100,00 (fibra) = 1640,00
    await page.getByRole("link", { name: "Resumo", exact: true }).click();
    await expect(page.getByText("R$ 1.640,00").first()).toBeVisible();
  });
});
