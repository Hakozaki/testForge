import pytest

from cadastro import create_app


@pytest.fixture
def app():
    return create_app({"TESTING": True})


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def sessao_admin(client):
    with client.session_transaction() as sessao:
        sessao["perfil"] = "admin"


@pytest.fixture
def sessao_visitante(client):
    with client.session_transaction() as sessao:
        sessao["perfil"] = "visitante"
