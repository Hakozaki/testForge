package br.exemplo.processos;

public interface HistoricoRepository {
    void registrar(String numero, String origem, String destino);

    int contarEntregas(String numero, String destino);
}
