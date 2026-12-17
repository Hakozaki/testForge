# FastAPI

Leia também `references/python.md`.

## Evidências

Instância `FastAPI(...)`, `APIRouter`, `Depends(...)`, `fastapi` e `httpx` nas dependências, `TestClient` nos testes.

## Cliente de teste

- Síncrono: `fastapi.testclient.TestClient`. Use **como context manager** (`with TestClient(app) as client:`) para disparar `lifespan`/eventos de startup e shutdown.
- Assíncrono (quando o teste precisa de `await`, ex.: banco async): `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")` com `pytest-asyncio`/`anyio`. Lifespan não é disparado automaticamente nesse caso: use `asgi-lifespan` se já existir ou chame o contexto explicitamente.

## Dependências

Substitua dependências com `app.dependency_overrides` e **restaure após cada caso** — vazamento de override é causa comum de testes que passam sozinhos e falham em conjunto:

```python
@pytest.fixture
def client(repositorio):
    app.dependency_overrides[get_repositorio] = lambda: repositorio
    with TestClient(app) as cliente:
        yield cliente
    app.dependency_overrides.clear()
```

Prefira substituir a **fronteira** (repositório, cliente HTTP externo, usuário autenticado) e manter validação, serialização e regras reais.

## O que verificar

- Contrato: status **e** corpo (`resposta.json()`), cabeçalhos relevantes.
- Validação Pydantic: entradas vazias, malformadas, tipos errados e limites → 422 com o campo esperado em `detail`.
- Efeito persistido: após POST/PUT/DELETE, confira o repositório/banco — inclusive que **nada** foi gravado quando a requisição é recusada (413, 403, 422).
- Autenticação/autorização: sobrescreva a dependência de usuário atual por perfil; teste o perfil sem permissão.
- `response_model` filtrando campos sensíveis: verifique que o campo **não** aparece.

```python
def test_documento_acima_do_limite_e_recusado_sem_gravar(client, repositorio):
    resposta = client.post("/documentos", json={"nome": "grande.pdf", "tamanho_mb": 11})
    assert resposta.status_code == 413
    assert repositorio.contar() == 0
```
