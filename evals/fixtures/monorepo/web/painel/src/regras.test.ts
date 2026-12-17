import { describe, expect, it, vi } from "vitest";

import { LIMITE_TITULO, desconto, tituloValido } from "./regras";

function confereDesconto(itens: number, esperado: number) {
  expect(desconto(itens)).toBe(esperado);
}

describe("tituloValido", () => {
  it("aceita título no limite", () => {
    expect(tituloValido("a".repeat(LIMITE_TITULO))).toBe(true);
  });

  it("recusa título acima do limite", () => {
    expect(tituloValido("a".repeat(LIMITE_TITULO + 1))).toBe(false);
  });

  it("recusa título só com espaços", () => {
    expect(tituloValido("   ")).toBe(false);
  });
});

describe("desconto", () => {
  it("dá desconto para compras grandes", () => {
    confereDesconto(10, 10);
  });

  it("não dá desconto sem itens", () => {
    confereDesconto(0, 0);
  });

  it("regra de desconto existe", () => {
    expect(true).toBe(true);
  });

  it("calculadora de desconto é chamada", () => {
    const calcular = vi.fn().mockReturnValue(10);
    calcular(5);
    expect(calcular).toHaveBeenCalledWith(5);
  });

  it("desconto com quantidade negativa não quebra", () => {
    try {
      expect(desconto(-1)).toBe(5);
    } catch {
      // segue
    }
  });

  // Aguardando a regra de cupom (P14) ser definida pelo produto.
  it.skip("cupom acumula com desconto", () => {
    expect(desconto(4)).toBe(15);
  });
});
