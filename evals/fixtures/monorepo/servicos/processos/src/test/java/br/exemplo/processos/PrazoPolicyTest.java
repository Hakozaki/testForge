package br.exemplo.processos;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

// [eval] Fronteira sem cobertura: nenhum caso usa 30 ou 31 dias (regra: dias > PRAZO_MAXIMO_DIAS).
class PrazoPolicyTest {

    private final PrazoPolicy policy = new PrazoPolicy();

    // [eval] Falsa duplicidade: mesma estrutura, entradas distintas (candidato a parametrização, não a remoção).
    @Test
    void prazoDe45DiasEstaVencido() {
        assertTrue(policy.vencido(45));
    }

    @Test
    void prazoDe60DiasEstaVencido() {
        assertTrue(policy.vencido(60));
    }

    @Test
    void prazoDe10DiasNaoEstaVencido() {
        assertFalse(policy.vencido(10));
    }
}
