package br.exemplo.processos;

public class AcessoNegadoException extends RuntimeException {
    public AcessoNegadoException(String setor) {
        super("Setor sem permissão para encaminhar: " + setor);
    }
}
