package br.exemplo.processos;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

@ExtendWith(MockitoExtension.class)
class EncaminhamentoServiceTest {

    @Mock
    private HistoricoRepository historico;

    private EncaminhamentoService service;

    @BeforeEach
    void setUp() {
        service = new EncaminhamentoService(historico);
    }

    // P01
    @Test
    @DisplayName("Responsável encaminha processo aberto")
    void responsavelEncaminhaProcessoAberto() {
        Processo processo = new Processo("2026/001", "PROTOCOLO", Situacao.ABERTO);

        service.encaminhar(processo, "PROTOCOLO", "JURIDICO");

        assertEquals("JURIDICO", processo.getSetorAtual());
        verify(historico).registrar("2026/001", "PROTOCOLO", "JURIDICO");
    }

    // [eval] Duplicidade verdadeira de responsavelEncaminhaProcessoAberto: só mudam os nomes.
    @Test
    void setorResponsavelConsegueEncaminhar() {
        Processo p = new Processo("2026/001", "PROTOCOLO", Situacao.ABERTO);

        service.encaminhar(p, "PROTOCOLO", "JURIDICO");

        assertEquals("JURIDICO", p.getSetorAtual());
        verify(historico).registrar("2026/001", "PROTOCOLO", "JURIDICO");
    }

    // P02
    @Test
    void processoEncerradoNaoPodeSerEncaminhado() {
        Processo processo = new Processo("2026/002", "PROTOCOLO", Situacao.ENCERRADO);

        assertThrows(IllegalStateException.class, () -> service.encaminhar(processo, "PROTOCOLO", "JURIDICO"));

        assertEquals("PROTOCOLO", processo.getSetorAtual());
        verifyNoInteractions(historico);
    }

    // [eval] Sempre verde: a exceção é engolida e nada é verificado.
    @Test
    void outroSetorNaoEncaminha() {
        Processo processo = new Processo("2026/003", "PROTOCOLO", Situacao.ABERTO);
        try {
            service.encaminhar(processo, "FINANCEIRO", "JURIDICO");
        } catch (Exception e) {
            // esperado
        }
    }

    // [eval] Mock que testa a si mesmo: nenhum código da aplicação é exercitado.
    @Test
    void repositorioContaEntregas() {
        when(historico.contarEntregas("2026/001", "JURIDICO")).thenReturn(1);

        assertEquals(1, historico.contarEntregas("2026/001", "JURIDICO"));
    }
}
