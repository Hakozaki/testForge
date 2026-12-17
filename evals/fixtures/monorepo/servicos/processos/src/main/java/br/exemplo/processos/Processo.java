package br.exemplo.processos;

public class Processo {
    private final String numero;
    private final String setorResponsavel;
    private final Situacao situacao;
    private String setorAtual;

    public Processo(String numero, String setorResponsavel, Situacao situacao) {
        this.numero = numero;
        this.setorResponsavel = setorResponsavel;
        this.situacao = situacao;
        this.setorAtual = setorResponsavel;
    }

    public String getNumero() {
        return numero;
    }

    public String getSetorResponsavel() {
        return setorResponsavel;
    }

    public Situacao getSituacao() {
        return situacao;
    }

    public String getSetorAtual() {
        return setorAtual;
    }

    void moverPara(String destino) {
        this.setorAtual = destino;
    }
}
