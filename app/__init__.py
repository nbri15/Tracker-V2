"""Application factory for the assessment tracker."""

import os

import click
from flask import Flask, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import func, inspect, text

from werkzeug.middleware.proxy_fix import ProxyFix

from config import config_by_name
from .extensions import csrf, db, login_manager, migrate
from .services import display_band_short, format_subject_name, get_term_label, get_tracker_mode_label, get_writing_band_label, short_band_label
from .security import PASSWORD_STAMP_SESSION_KEY, LoginThrottle, has_published_password, password_problem, password_stamp, stamp_user_id
from .services.gender import normalize_gender
from .utils import current_school_id, is_demo_user


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application instance."""

    app = Flask(__name__, instance_relative_config=True)

    selected_config = config_name or os.environ.get('APP_ENV') or os.environ.get('FLASK_ENV', 'default')
    if not config_name and os.environ.get('DATABASE_URL') and selected_config == 'default':
        selected_config = 'production'
    app.config.from_object(config_by_name.get(selected_config, config_by_name['default']))

    if app.config.get('ENV') == 'production' and app.config.get('SECRET_KEY') in (None, '', 'dev-secret-key-change-me'):
        raise RuntimeError('Set a private SECRET_KEY before starting Class Compass in production.')

    if app.config.get('ENV') == 'production':
        # Render terminates HTTPS in front of the app; trust exactly one proxy hop so the
        # real client address (used by the login limiter) and https scheme are correct.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
        if app.config.get('DEMO_MODE'):
            app.logger.warning('DEMO_MODE is enabled in production: demo logins are shown on the sign-in page. Turn it off before real pupil data is used.')

    app.extensions['login_throttle'] = LoginThrottle(
        max_attempts=app.config.get('LOGIN_MAX_ATTEMPTS', 5),
        window_seconds=app.config.get('LOGIN_WINDOW_SECONDS', 900),
        max_ip_attempts=app.config.get('LOGIN_MAX_ATTEMPTS_PER_IP', 30),
    )

    register_extensions(app)
    register_blueprints(app)
    register_request_guards(app)
    register_error_handlers(app)
    register_template_helpers(app)
    register_shell_context(app)
    register_cli_commands(app)
    bootstrap_academic_years(app)
    bootstrap_gender_values(app)
    bootstrap_admin_from_env(app)
    bootstrap_demo_data(app)

    return app


def register_extensions(app: Flask) -> None:
    """Bind Flask extensions to the application."""

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)


def register_blueprints(app: Flask) -> None:
    """Register all blueprint modules."""

    from .assessment_workflow import assessment_bp
    from .admin import admin_bp
    from .auth import auth_bp
    from .dashboards import dashboards_bp
    from .teacher import teacher_bp
    from .pupils import pupils_bp
    from .executive import executive_bp
    from .legal import legal_bp
    from .fundamentals import fundamentals_bp

    app.register_blueprint(assessment_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboards_bp)
    app.register_blueprint(teacher_bp)
    app.register_blueprint(pupils_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(executive_bp)
    app.register_blueprint(legal_bp)
    app.register_blueprint(fundamentals_bp)


@login_manager.user_loader
def load_user(user_id: str):
    from .models import User

    user = User.query.get(int(user_id))
    if user is None:
        return None
    # Deactivating or archiving a school signs out its staff straight away, not just at their next
    # sign-in. (Deactivated users are already signed out because Flask-Login checks is_active.)
    school = user.school
    if not user.is_executive_admin and school is not None and (not school.is_active or school.is_archived):
        return None
    return user


def register_error_handlers(app: Flask) -> None:
    """Register a simple unauthorized flow and common error pages."""

    @login_manager.unauthorized_handler
    def unauthorized():
        next_url = request.path
        return redirect(url_for('auth.login', next=next_url))

    @app.errorhandler(403)
    def forbidden(error):
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404

    @app.errorhandler(400)
    def bad_request(error):
        return render_template('errors/400.html'), 400

    @app.errorhandler(413)
    def too_large(error):
        return render_template('errors/413.html'), 413

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        app.logger.exception('Unhandled application error', exc_info=error)
        return render_template('errors/500.html'), 500


def register_request_guards(app: Flask) -> None:
    """Apply application-wide access guards."""

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'same-origin')
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        response.headers.setdefault(
            'Content-Security-Policy',
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data:; "
            "font-src 'self' https://cdn.jsdelivr.net; connect-src 'self'; frame-ancestors 'none';",
        )
        if app.config.get('ENV') == 'production':
            response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
        return response

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        db.session.remove()


    @app.before_request
    def sign_out_after_password_change():
        if not current_user.is_authenticated:
            return None
        from flask import flash, session
        from flask_login import logout_user

        current_stamp = password_stamp(current_user.password_hash, current_user.id)
        saved_stamp = session.get(PASSWORD_STAMP_SESSION_KEY)
        if saved_stamp is None or stamp_user_id(saved_stamp) != str(current_user.id):
            # Sessions from before this check existed (or a stamp for a different account): start tracking now.
            session[PASSWORD_STAMP_SESSION_KEY] = current_stamp
            return None
        if saved_stamp != current_stamp:
            logout_user()
            session.pop(PASSWORD_STAMP_SESSION_KEY, None)
            flash('Your password was changed, so you have been signed out. Please sign in again.', 'warning')
            return redirect(url_for('auth.login'))
        return None

    @app.before_request
    def force_password_change():
        if not current_user.is_authenticated or not getattr(current_user, 'require_password_change', False):
            return None
        if request.endpoint in {'auth.change_password', 'auth.logout', 'static', 'dashboards.web_manifest', 'dashboards.healthz'}:
            return None
        return redirect(url_for('auth.change_password'))


def register_template_helpers(app: Flask) -> None:
    """Expose common formatting helpers to templates."""

    app.jinja_env.filters['short_band'] = short_band_label

    app.jinja_env.globals.update(
        format_subject_name=format_subject_name,
        get_term_label=get_term_label,
        get_writing_band_label=get_writing_band_label,
        display_band_short=display_band_short,
        short_band_label=short_band_label,
        get_tracker_mode_label=get_tracker_mode_label,
        demo_mode=app.config.get('DEMO_MODE', False),
        is_demo_user=is_demo_user,
        demo_credentials=(
            ('demo_admin', 'demo123'),
            ('demo_teacher', 'demo123'),
        ),
    )

    @app.context_processor
    def inject_viewing_year_notice():
        if not current_user.is_authenticated:
            return {'viewing_year_notice': None}
        try:
            from .services.assessments import viewing_year_notice

            return {'viewing_year_notice': viewing_year_notice()}
        except Exception:  # a banner must never break a page
            app.logger.warning('Could not work out the viewing-year banner.', exc_info=True)
            return {'viewing_year_notice': None}

    @app.context_processor
    def inject_school_context():
        from .models import School

        if not current_user.is_authenticated:
            return {'selected_school_id': None, 'accessible_schools': []}

        if current_user.is_executive_admin:
            schools = School.query.order_by(School.name).all()
            return {'selected_school_id': current_school_id(), 'accessible_schools': schools}

        school = current_user.school
        return {'selected_school_id': school.id if school else None, 'accessible_schools': [school] if school else []}


def register_shell_context(app: Flask) -> None:
    """Add common objects to the Flask shell for quick debugging."""

    from . import models

    @app.shell_context_processor
    def shell_context():
        return {
            'db': db,
            'models': models,
        }


def register_cli_commands(app: Flask) -> None:
    """Register custom CLI utilities for production-safe administration."""

    from .fundamentals.cli import fundamentals_cli

    app.cli.add_command(fundamentals_cli)

    @app.cli.command('create-admin')
    @click.option('--username', envvar='ADMIN_USERNAME', default='admin', show_default=True)
    @click.option('--password', envvar='ADMIN_PASSWORD', prompt=True, hide_input=True, confirmation_prompt=True)
    @click.option('--force-password-change', is_flag=True, default=False)
    def create_admin_command(username: str, password: str, force_password_change: bool) -> None:
        """Create the first admin user if no admin exists; otherwise no-op."""

        from .models import User

        existing_admin = User.query.filter(User.role.in_(['admin', 'executive_admin'])).first()
        if existing_admin:
            click.echo(f"Admin user already exists ({existing_admin.username}). No changes made.")
            return
        problem = password_problem(password, username)
        if problem:
            raise click.ClickException(problem)

        user = User(username=username.strip(), role='executive_admin', legacy_is_admin=True, is_active=True, require_password_change=force_password_change)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f"Created admin user '{user.username}'.")


def bootstrap_admin_from_env(app: Flask) -> None:
    """Create an initial admin account from environment variables when needed."""

    username = (app.config.get('BOOTSTRAP_ADMIN_USERNAME') or os.environ.get('BOOTSTRAP_ADMIN_USERNAME') or '').strip()
    password = app.config.get('BOOTSTRAP_ADMIN_PASSWORD') or os.environ.get('BOOTSTRAP_ADMIN_PASSWORD') or ''
    if not username or not password:
        return

    from .models import User

    with app.app_context():
        inspector = inspect(db.engine)
        if not inspector.has_table(User.__tablename__):
            return

        problem = password_problem(password, username)

        # Recovery path: production refuses passwords published in the code. If the named executive
        # account still has one of those, replace it with BOOTSTRAP_ADMIN_PASSWORD so the owner can get
        # back in (Render's free plan has no shell). Accounts with any other password are never touched.
        named_executive = User.query.filter(
            User.role == 'executive_admin',
            func.lower(User.username) == username.lower(),
        ).first()
        if named_executive is not None:
            if app.config.get('BLOCK_PUBLISHED_PASSWORDS') and has_published_password(named_executive):
                if problem:
                    app.logger.error('BOOTSTRAP_ADMIN_PASSWORD was not used: %s', problem)
                    return
                named_executive.set_password(password)
                named_executive.require_password_change = False
                db.session.commit()
                app.logger.warning(
                    'Replaced a publicly known password on executive account %s using BOOTSTRAP_ADMIN_PASSWORD. '
                    'Remove BOOTSTRAP_ADMIN_USERNAME/BOOTSTRAP_ADMIN_PASSWORD from the environment now.',
                    named_executive.username,
                )
            return

        existing_admin = User.query.filter(User.role.in_(['admin', 'executive_admin'])).first()
        if existing_admin:
            return

        if problem:
            app.logger.error('BOOTSTRAP_ADMIN_PASSWORD was not used: %s', problem)
            return

        user = User(username=username, role='executive_admin', legacy_is_admin=True, is_active=True)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()


def bootstrap_academic_years(app: Flask) -> None:
    """Ensure baseline academic-year records exist at startup."""

    with app.app_context():
        inspector = inspect(db.engine)
        if not inspector.has_table('academic_years'):
            return
        try:
            from .services.setup import ensure_default_academic_years

            ensure_default_academic_years()
        except Exception:
            db.session.rollback()
            app.logger.warning('Academic year bootstrap failed.', exc_info=True)

def bootstrap_demo_data(app: Flask) -> None:
    """Seed demo data at startup only when explicit demo mode is enabled."""

    if not app.config.get('DEMO_MODE', False):
        return
    with app.app_context():
        try:
            from seed_demo import seed_demo_data

            seed_demo_data()
        except Exception:
            app.logger.warning('Demo data bootstrap failed.', exc_info=True)


def bootstrap_gender_values(app: Flask) -> None:
    """Normalize historical pupil gender values to canonical labels."""

    with app.app_context():
        inspector = inspect(db.engine)
        if not inspector.has_table('pupils'):
            return
        try:
            db.session.execute(text("UPDATE pupils SET gender = 'Male' WHERE LOWER(TRIM(gender)) IN ('m','male')"))
            db.session.execute(text("UPDATE pupils SET gender = 'Female' WHERE LOWER(TRIM(gender)) IN ('f','female')"))
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.warning('Gender normalization bootstrap failed.', exc_info=True)
