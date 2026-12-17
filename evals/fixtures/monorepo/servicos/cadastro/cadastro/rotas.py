from flask import Blueprint, current_app, jsonify, request, session

from cadastro.regras import maior_de_idade

bp = Blueprint("pessoas", __name__)


@bp.get("/saude")
def saude():
    return jsonify(status="ok")


@bp.post("/pessoas")
def cadastrar():
    dados = request.get_json(silent=True) or {}
    nome = (dados.get("nome") or "").strip()
    idade = dados.get("idade")
    if not nome or not isinstance(idade, int):
        return jsonify(erro="nome e idade são obrigatórios"), 400
    if not maior_de_idade(idade):
        return jsonify(erro="cadastro permitido apenas para maiores de idade"), 422
    current_app.extensions["pessoas"].append({"nome": nome, "idade": idade})
    return jsonify(nome=nome), 201


@bp.get("/pessoas")
def listar():
    if session.get("perfil") != "admin":
        return jsonify(erro="acesso negado"), 403
    return jsonify(current_app.extensions["pessoas"])
