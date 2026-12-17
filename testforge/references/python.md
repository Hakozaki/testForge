# Python

## Executor e ferramentas

- **pytest** se houver `pytest` nas dependências, `[tool.pytest.ini_options]`/`pytest.ini`/`setup.cfg [tool:pytest]`/`tox.ini [pytest]` ou `conftest.py`. Preferido em projetos novos.
- **unittest** (ou `django.test`) quando adotado: mantenha o estilo. pytest executa `TestCase`, mas não converta testes sem pedido.
- Prefixe com o gerenciador do projeto: `uv run`, `poetry run`, `pipenv run`; ou `tox -e`, `nox -s`, `make test` se for o caminho da CI.
- Plugins só se já declarados ou com necessidade clara registrada: `pytest-cov` (cobertura), `hypothesis` (propriedades), `pytest-asyncio`/`anyio`, `freezegun`/`time-machine`, `factory_boy`, `pytest-randomly`, `pytest-xdist`.

## Comandos

| Objetivo | Comando |
|---|---|
| Suíte | `python -m pytest -q` |
| Seleção | `python -m pytest tests/test_api.py::test_x -q` · `-k expressao` |
| Cobertura de branches | `python -m pytest --cov=<pacote> --cov-branch --cov-report=xml` → `coverage.xml` |
| Sem pytest-cov | `coverage run --branch -m pytest && coverage xml` |
| Ordem aleatória | `-p randomly -p "randomly_seed=1234"` (pytest-randomly) — registre a semente |
| Repetição | `scripts/run.py --repeat 5` |
| Mutações | `mutmut run --paths-to-mutate <arquivo>` |
| Não sujar o repositório (auditoria) | `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider` |

`run.py` acrescenta `--junitxml` automaticamente quando o comando contém `pytest`.

## Padrões

```python
import pytest

from cadastro.regras import IDADE_MINIMA, maior_de_idade, validar_idade


@pytest.mark.parametrize(
    ("idade", "esperado"),
    [
        pytest.param(IDADE_MINIMA - 1, False, id="um-ano-abaixo-do-limite"),
        pytest.param(IDADE_MINIMA, True, id="exatamente-no-limite"),
    ],
)
def test_maioridade_na_fronteira(idade, esperado):
    assert maior_de_idade(idade) is esperado


def test_idade_negativa_e_recusada():
    with pytest.raises(ValueError, match="idade"):
        validar_idade(-1)
```

- **Fixtures**: reutilize as do `conftest.py` existente antes de criar novas. Escopo `function` por padrão; amplie (`module`/`session`) só para recursos caros e imutáveis. Use `yield` para limpeza garantida.
- **Parametrização**: cada entrada com `id` legível. Não junte cenários de regras diferentes num único parametrize.
- **Isolamento**: nada de estado global compartilhado entre testes (singletons, caches, `dependency_overrides`, variáveis de módulo). Restaure com fixture `yield` ou `monkeypatch`. Use `tmp_path` para arquivos.
- **Mocks**: `unittest.mock.patch` no ponto onde o nome é **usado**, não onde é definido. Prefira `autospec=True`. Simule só fronteiras (HTTP externo, e-mail, relógio).
- **Tempo**: `freezegun`/`time-machine` ou relógio injetado. **Aleatoriedade**: semente fixa.
- **Assíncrono**: `pytest-asyncio` (`@pytest.mark.asyncio`) ou `anyio`, conforme o projeto.
- **Hypothesis**: útil para invariantes (ida e volta de serialização, monotonicidade de cálculo). Registre `@example(...)` para as fronteiras conhecidas.
- Skip/xfail sempre com `reason=`.
