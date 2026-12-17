from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.regras import classificar_tamanho
from app.repositorio import RepositorioDocumentos, get_repositorio

app = FastAPI(title="documentos")


class NovoDocumento(BaseModel):
    nome: str = Field(min_length=1)
    tamanho_mb: float


@app.post("/documentos", status_code=201)
def criar_documento(dados: NovoDocumento, repo: RepositorioDocumentos = Depends(get_repositorio)) -> dict:
    situacao = classificar_tamanho(dados.tamanho_mb)
    if situacao == "excedido":
        raise HTTPException(status_code=413, detail="Documento acima do limite")
    if situacao == "invalido":
        raise HTTPException(status_code=422, detail="Tamanho inválido")
    return {"id": repo.salvar(dados.model_dump())}


@app.get("/documentos/{documento_id}")
def obter_documento(documento_id: int, repo: RepositorioDocumentos = Depends(get_repositorio)) -> dict:
    documento = repo.obter(documento_id)
    if documento is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado")
    return documento
