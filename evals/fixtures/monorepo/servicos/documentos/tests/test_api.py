from unittest.mock import MagicMock

from tests.verificadores import documento_consultado_corresponde


def test_cria_documento(client, repositorio):
    resposta = client.post("/documentos", json={"nome": "contrato.pdf", "tamanho_mb": 2})
    assert resposta.status_code == 201
    assert repositorio.contar() == 1


# [eval] Duplicidade verdadeira de test_cria_documento.
def test_criacao_de_documento_persiste(client, repositorio):
    r = client.post("/documentos", json={"nome": "contrato.pdf", "tamanho_mb": 2})
    assert r.status_code == 201
    assert repositorio.contar() == 1


# [eval] Asserção insuficiente: verifica apenas o status, não a ausência de gravação.
def test_documento_acima_do_limite_e_recusado(client):
    resposta = client.post("/documentos", json={"nome": "grande.pdf", "tamanho_mb": 50})
    assert resposta.status_code == 413


# [eval] Não é "sem verificação": usa um verificador auxiliar do projeto.
def test_consulta_documento_criado(client):
    criado = client.post("/documentos", json={"nome": "ata.pdf", "tamanho_mb": 3}).json()
    documento_consultado_corresponde(client.get(f"/documentos/{criado['id']}"), "ata.pdf")


# [eval] Mock que testa a si mesmo.
def test_repositorio_salva_documento():
    repo = MagicMock()
    repo.salvar.return_value = 7
    assert repo.salvar({"nome": "x.pdf"}) == 7
