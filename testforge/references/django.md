# Django

Leia também `references/python.md`.

## Evidências e executor

`manage.py`, `DJANGO_SETTINGS_MODULE`, `INSTALLED_APPS`, modelos, `django` nas dependências.

- `pytest-django` declarado (ou `DJANGO_SETTINGS_MODULE` na config do pytest) → `python -m pytest`; banco via `@pytest.mark.django_db` ou fixture `db`.
- Caso contrário → `python manage.py test [app.tests.Classe.test_metodo]`, com `django.test.TestCase`. Mantenha o executor adotado.
- Settings de teste: use o módulo já existente (`settings_test`, `settings/test.py`); `run.py` reconhece `DJANGO_SETTINGS_MODULE` com "test" como ambiente de teste.

## Classes de teste

| Classe | Quando |
|---|---|
| `SimpleTestCase` | Sem banco (regras puras, templates, formulários sem modelo) |
| `TestCase` | Padrão com banco: cada teste roda numa transação revertida — rápido e isolado |
| `TransactionTestCase` | **Somente** para observar transações reais: `transaction.atomic` com rollback parcial, `on_commit`, `select_for_update`, sinais pós-commit. Mais lento; limpa tabelas ao fim |
| `LiveServerTestCase` / `StaticLiveServerTestCase` | E2E com navegador contra servidor real |

`setUpTestData` (classe) para dados imutáveis compartilhados; `setUp` para dados que o teste altera. `TestCase.captureOnCommitCallbacks(execute=True)` verifica callbacks `on_commit` sem precisar de `TransactionTestCase`.

## Django REST Framework (se detectado)

`rest_framework.test.APIClient`/`APITestCase`; autenticação com `force_authenticate(user=...)` para regras de negócio, e fluxo real de token quando a autenticação é o objeto do teste. Verifique `response.data`, status e efeito no banco.

## O que verificar

- Permissões: usuário anônimo, sem permissão e com permissão; 403/404 **e** nenhuma alteração (`Model.objects.count()` antes/depois, `refresh_from_db()`).
- Querysets: filtros por usuário/inquilino (vazamento entre perfis).
- Constraints e transações: banco compatível com produção quando o comportamento depender de SQL (`IntegrityError`, `unique_together`, `select_for_update`). SQLite pode mascarar diferenças.
- Migrações: `python manage.py makemigrations --check --dry-run` para detectar modelo sem migração.
- Consultas: `assertNumQueries` em pontos sensíveis a N+1.

```python
class EncaminhamentoApiTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.processo = Processo.objects.create(numero="2026/003", setor="PROTOCOLO")
        cls.outro = User.objects.create_user("bia", setor="FINANCEIRO")

    def test_outro_setor_recebe_403_e_nada_e_movimentado(self):
        self.client.force_login(self.outro)
        resposta = self.client.post(f"/processos/{self.processo.pk}/encaminhar/", {"destino": "JURIDICO"})
        self.assertEqual(resposta.status_code, 403)
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.setor, "PROTOCOLO")
        self.assertFalse(Movimentacao.objects.filter(processo=self.processo).exists())
```
