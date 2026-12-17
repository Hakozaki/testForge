import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.repositorio import RepositorioDocumentos, get_repositorio


@pytest.fixture
def repositorio():
    return RepositorioDocumentos()


@pytest.fixture
def client(repositorio):
    app.dependency_overrides[get_repositorio] = lambda: repositorio
    with TestClient(app) as cliente:
        yield cliente
    app.dependency_overrides.clear()

