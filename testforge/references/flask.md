# Flask

Leia também `references/python.md`.

## Evidências

`Flask(__name__)`, fábrica `create_app(...)`, `Blueprint`, `flask` nas dependências, `app.test_client()` nos testes. `pytest-flask` só se já declarado.

## Aplicação de teste

Crie uma aplicação **nova por teste** pela fábrica, com configuração de teste explícita:

```python
@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "<banco descartável>"})
    # preparar esquema/dados aqui
    yield app
    # limpar somente o que foi criado

@pytest.fixture
def client(app):
    return app.test_client()
```

Se não houver fábrica (instância global), não refatore produção: isole o estado com fixtures que restauram `app.config` e dados após cada teste e registre a limitação.

## Contextos

- Requisições: `client.get/post(...)`; `json=` para corpo JSON.
- Código que usa `current_app`/`g` fora de requisição: `with app.app_context():`.
- Código que depende de `request`: `with app.test_request_context("/caminho", method="POST", json=...):`.
- Sessão: prepare com `with client.session_transaction() as sessao: sessao["perfil"] = "admin"`; verifique depois da requisição da mesma forma.

## Isolamento entre requisições

- Cada `client` mantém cookies: use um cliente por usuário/sessão e verifique que a sessão de um não vaza para o outro.
- `app.extensions`, caches e variáveis de módulo persistem enquanto a aplicação existir: por isso, aplicação nova por teste.
- Extensões (Flask-SQLAlchemy, Flask-Login): siga a forma de inicialização do projeto (`init_app`). Com Flask-Login, autentique pelo fluxo real ou pela sessão, conforme os testes existentes.

## O que verificar

Status **e** corpo (`resposta.get_json()`), redirecionamentos (`follow_redirects=True` só quando o destino importa), efeito persistido, e ausência de gravação nas respostas 4xx. Perfis diferentes em fixtures distintas (`sessao_admin`, `sessao_visitante`) — testes com o mesmo corpo e perfis diferentes **não** são duplicados.
