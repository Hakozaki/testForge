from django.http import JsonResponse

from avisos.models import Aviso
from avisos.regras import em_destaque


def listar_avisos(request):
    avisos = Aviso.objects.filter(publicado=True).order_by("id")
    return JsonResponse([{"titulo": a.titulo, "destaque": em_destaque(a)} for a in avisos], safe=False)
