from django.db import models


class Aviso(models.Model):
    titulo = models.CharField(max_length=120)
    publicado = models.BooleanField(default=False)
    prioridade = models.PositiveSmallIntegerField(default=1)
