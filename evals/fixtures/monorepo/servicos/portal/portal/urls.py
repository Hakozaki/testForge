from django.urls import path

from avisos.views import listar_avisos

urlpatterns = [path("avisos/", listar_avisos)]
