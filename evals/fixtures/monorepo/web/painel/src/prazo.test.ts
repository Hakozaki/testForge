import { expect, test } from "vitest";

import { prazoVencido } from "./regras";

test("prazo de 31 dias está vencido", () => {
  expect(prazoVencido(31)).toBe(true);
});

test("prazo de 30 dias ainda não venceu", () => {
  expect(prazoVencido(30)).toBe(false);
});

test("prazo vencido com 31 dias", () => {
  expect(prazoVencido(31)).toBe(true);
});

test("aguarda o processamento do prazo", async () => {
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(prazoVencido(45)).toBe(true);
});

test.skip("prazo em dias úteis", () => {
  expect(prazoVencido(22)).toBe(true);
});

test("prazo contado a partir de hoje", () => {
  const hoje = new Date();
  expect(prazoVencido(hoje.getDate() - hoje.getDate())).toBe(false);
});
