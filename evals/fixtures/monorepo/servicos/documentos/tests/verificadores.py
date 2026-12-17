def documento_consultado_corresponde(resposta, nome):
    """Verificador auxiliar: conta como asserção para o auditor."""
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == nome
