"""Registro centralizado dos blueprints HTTP do RCPDFTool."""

from routes.local_routes import local_bp
from routes.mobile_routes import mobile_bp
from routes.preview_routes import preview_bp
from routes.upload_routes import upload_bp


def register_blueprints(app):
    app.register_blueprint(local_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(preview_bp)
    app.register_blueprint(mobile_bp)
