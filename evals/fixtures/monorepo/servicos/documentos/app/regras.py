TAMANHO_MAXIMO_MB = 10


def classificar_tamanho(tamanho_mb: float) -> str:
    """Documento precisa ter tamanho positivo e no máximo TAMANHO_MAXIMO_MB."""
    if tamanho_mb <= 0:
        return "invalido"
    if tamanho_mb > TAMANHO_MAXIMO_MB:
        return "excedido"
    return "permitido"
