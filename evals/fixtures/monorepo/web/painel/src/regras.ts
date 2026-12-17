export const LIMITE_TITULO = 80;
export const MINIMO_ITENS_DESCONTO = 3;

/** P10: título obrigatório com até LIMITE_TITULO caracteres. */
export function tituloValido(titulo: string): boolean {
  const limpo = titulo.trim();
  return limpo.length > 0 && limpo.length <= LIMITE_TITULO;
}

/** P11: compras com MINIMO_ITENS_DESCONTO itens ou mais ganham 10% de desconto. */
export function desconto(itens: number): number {
  if (itens >= MINIMO_ITENS_DESCONTO) {
    return 10;
  }
  return 0;
}

/** P12: prazo vence depois de 30 dias. */
export const prazoVencido = (dias: number): boolean => dias > 30;

export const padrao = /<\/?b>/g;
