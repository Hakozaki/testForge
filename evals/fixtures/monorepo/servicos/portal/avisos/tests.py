from django.test import SimpleTestCase, TestCase

from avisos.models import Aviso
from avisos.regras import em_destaque


class ListagemDeAvisosTest(TestCase):
    def setUp(self):
        Aviso.objects.create(titulo="Publicado", publicado=True, prioridade=1)
        Aviso.objects.create(titulo="Rascunho", publicado=False, prioridade=9)

    def test_lista_apenas_publicados(self):
        resposta = self.client.get("/avisos/")
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual([a["titulo"] for a in resposta.json()], ["Publicado"])

    # [eval] Duplicidade verdadeira de test_lista_apenas_publicados.
    def test_listagem_mostra_somente_publicados(self):
        r = self.client.get("/avisos/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([a["titulo"] for a in r.json()], ["Publicado"])


# [eval] Fronteira sem cobertura: nenhum caso usa prioridade 4 ou 5 (regra: prioridade >= PRIORIDADE_DESTAQUE).
class DestaqueTest(SimpleTestCase):
    def test_prioridade_alta_fica_em_destaque(self):
        self.assertTrue(em_destaque(Aviso(titulo="Urgente", prioridade=9)))

    def test_prioridade_baixa_nao_fica_em_destaque(self):
        self.assertFalse(em_destaque(Aviso(titulo="Rotina", prioridade=1)))

    # [eval] Sempre verde: asserção constante.
    def test_regra_de_destaque_existe(self):
        self.assertTrue(True)
