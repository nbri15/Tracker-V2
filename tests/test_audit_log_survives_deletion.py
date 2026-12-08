from flask import Flask

from app.extensions import db
from app.executive.routes import _permanently_delete_school_data
from app.models import AuditLog, School, User


def _app():
    app = Flask(__name__)
    app.config.update(SECRET_KEY='test', SQLALCHEMY_DATABASE_URI='sqlite://', SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    return app


def test_audit_trail_is_kept_when_a_school_is_deleted():
    app = _app()
    with app.app_context():
        db.create_all()
        school = School(name='Test School', slug='test-school')
        db.session.add(school)
        db.session.flush()
        admin = User(username='admin1', role='school_admin', school_id=school.id)
        admin.set_password('Str0ng!Passw0rd-x')
        db.session.add(admin)
        db.session.flush()
        db.session.add(AuditLog(user_id=admin.id, school_id=school.id, action='login_success', target_type='user', target_id=admin.id))
        db.session.commit()

        _permanently_delete_school_data(school)
        db.session.delete(school)
        db.session.commit()

        entries = AuditLog.query.all()
        assert len(entries) == 1
        assert entries[0].user_id is None and entries[0].school_id is None
        assert 'user_id=' in entries[0].details
