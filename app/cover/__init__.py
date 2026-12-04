from flask import Blueprint

cover_bp = Blueprint('cover', __name__, url_prefix='/cover')

from . import routes  # noqa: E402,F401
