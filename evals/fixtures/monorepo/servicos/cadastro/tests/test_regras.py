from cadastro.regras import maior_de_idade

# [eval] Falsa duplicidade: estrutura quase idêntica, mas 18 e 17 são os dois lados da fronteira.


def test_aceita_quem_tem_exatamente_18():
    assert maior_de_idade(18) is True


def test_recusa_quem_tem_17():
    assert maior_de_idade(17) is False
