package br.exemplo.processos;

/**
 * Regra ilustrativa: apenas o setor responsável pode encaminhar um processo aberto.
 */
public class EncaminhamentoService {
    private final HistoricoRepository historico;

    public EncaminhamentoService(HistoricoRepository historico) {
        this.historico = historico;
    }

    public void encaminhar(Processo processo, String setorUsuario, String destino) {
        if (processo.getSituacao() != Situacao.ABERTO) {
            throw new IllegalStateException("Processo não está aberto: " + processo.getNumero());
        }
        if (!processo.getSetorResponsavel().equals(setorUsuario)) {
            throw new AcessoNegadoException(setorUsuario);
        }
        historico.registrar(processo.getNumero(), processo.getSetorAtual(), destino);
        processo.moverPara(destino);
    }
}
