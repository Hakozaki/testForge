from app.regras import classificar_tamanho

# [eval] Fronteira sem cobertura: nenhum caso usa 10 ou 11 MB (regra: tamanho > TAMANHO_MAXIMO_MB).
# [eval] Os três casos abaixo são candidatos a parametrização, não duplicidades.


def test_documento_pequeno_e_permitido():
    assert classificar_tamanho(1) == "permitido"


def test_documento_grande_e_excedido():
    assert classificar_tamanho(50) == "excedido"


def test_tamanho_zero_e_invalido():
    assert classificar_tamanho(0) == "invalido"
