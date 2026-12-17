import os

from flask import Flask


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("CADASTRO_SECRET_KEY", "apenas-desenvolvimento")
    if config:
        app.config.update(config)
    app.extensions["pessoas"] = []

    from cadastro.rotas import bp

    app.register_blueprint(bp)
    return app
