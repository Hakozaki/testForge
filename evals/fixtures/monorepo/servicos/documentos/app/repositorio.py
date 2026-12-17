class RepositorioDocumentos:
    def __init__(self) -> None:
        self._documentos: dict[int, dict] = {}
        self._sequencia = 0

    def salvar(self, documento: dict) -> int:
        self._sequencia += 1
        self._documentos[self._sequencia] = {**documento, "id": self._sequencia}
        return self._sequencia

    def obter(self, documento_id: int) -> dict | None:
        return self._documentos.get(documento_id)

    def contar(self) -> int:
        return len(self._documentos)


_repositorio = RepositorioDocumentos()


def get_repositorio() -> RepositorioDocumentos:
    return _repositorio
