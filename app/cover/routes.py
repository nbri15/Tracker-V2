"""PPA / cover teacher: Foundation subjects for every class, and nothing else.

Cover accounts (role ``cover``) are blocked from every page except the ones listed in
COVER_ALLOWED_ENDPOINTS, so new pages are closed to them unless added here on purpose.
"""

from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.models import Pupil, SchoolClass
from app.teacher.routes import foundation_page
from app.utils import current_school_id, demo_filter_classes, role_required

from . import cover_bp

COVER_ALLOWED_ENDPOINTS = {
    'cover.home',
    'cover.foundation',
    'auth.logout',
    'auth.change_password',
    'dashboards.index',
    'dashboards.set_academic_year',
    'dashboards.web_manifest',
    'dashboards.healthz',
    'static',
}


@cover_bp.before_app_request
def keep_cover_accounts_to_foundation():
    if not current_user.is_authenticated or not getattr(current_user, 'is_cover', False):
        return None
    endpoint = request.endpoint
    if endpoint is None or endpoint in COVER_ALLOWED_ENDPOINTS or endpoint.startswith('legal.'):
        return None
    if request.method == 'GET':
        flash('Cover accounts can only use the Foundation tracker.', 'warning')
        return redirect(url_for('cover.home'))
    abort(403)


def _cover_classes():
    return (
        demo_filter_classes(SchoolClass.query.filter(SchoolClass.is_active.is_(True), SchoolClass.year_group != 0,
                                                     SchoolClass.school_id == current_school_id()))
        .order_by(SchoolClass.year_group, SchoolClass.name)
        .all()
    )


@cover_bp.route('/')
@login_required
@role_required('cover')
def home():
    classes = _cover_classes()
    return render_template('cover/home.html', classes=classes)


@cover_bp.route('/foundation/<int:class_id>', methods=['GET', 'POST'])
@login_required
@role_required('cover')
def foundation(class_id: int):
    school_class = next((c for c in _cover_classes() if c.id == class_id), None)
    if school_class is None:
        abort(404)
    return foundation_page(school_class, 'cover.foundation', {'class_id': class_id}, cover_view=True)
