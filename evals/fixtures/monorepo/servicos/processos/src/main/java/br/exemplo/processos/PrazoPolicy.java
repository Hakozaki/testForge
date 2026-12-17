package br.exemplo.processos;

public class PrazoPolicy {
    public static final int PRAZO_MAXIMO_DIAS = 30;

    public boolean vencido(int diasDecorridos) {
        return diasDecorridos > PRAZO_MAXIMO_DIAS;
    }
}
