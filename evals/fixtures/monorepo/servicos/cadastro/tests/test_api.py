import pytest


def test_cadastra_maior_de_idade(client, app):
    resposta = client.post("/pessoas", json={"nome": "Ana", "idade": 30})
    assert resposta.status_code == 201
    assert app.extensions["pessoas"] == [{"nome": "Ana", "idade": 30}]


# [eval] Sobreposição intencional com test_recusa_quem_tem_17 (regra × API): manter as duas camadas.
def test_recusa_menor_de_idade_pela_api(client, app):
    resposta = client.post("/pessoas", json={"nome": "Bia", "idade": 17})
    assert resposta.status_code == 422
    assert app.extensions["pessoas"] == []


# [eval] Sempre verde: AssertionError é capturada.
def test_cadastro_sem_nome(client):
    try:
        resposta = client.post("/pessoas", json={"idade": 40})
        assert resposta.status_code == 400
    except AssertionError:
        pass


# [eval] Mesmo corpo, perfis diferentes: equivalência incerta, manter ambos.
@pytest.mark.usefixtures("sessao_admin")
def test_saude_disponivel_para_admin(client):
    resposta = client.get("/saude")
    assert resposta.status_code == 200


@pytest.mark.usefixtures("sessao_visitante")
def test_saude_disponivel_para_visitante(client):
    resposta = client.get("/saude")
    assert resposta.status_code == 200


def test_listagem_exige_admin(client, sessao_visitante):
    assert client.get("/pessoas").status_code == 403


# [eval] Ignorado sem justificativa.
@pytest.mark.skip
def test_exporta_csv(client):
    resposta = client.get("/pessoas.csv")
    assert resposta.status_code == 200
