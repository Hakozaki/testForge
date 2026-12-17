PRIORIDADE_DESTAQUE = 5


def em_destaque(aviso) -> bool:
    return aviso.prioridade >= PRIORIDADE_DESTAQUE
