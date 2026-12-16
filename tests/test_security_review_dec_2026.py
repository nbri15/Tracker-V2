"""Regression tests for the December 2026 security review. All names and passwords are synthetic."""
import re
from pathlib import Path

import pytest

from app import bootstrap_admin_from_env, create_app, load_user
from app.extensions import db, login_manager
from app.models import AcademicYear, Pupil, School, SchoolClass, User
from app.security import PUBLISHED_PASSWORDS
from config import Config, config_by_name

STRONG = 'synthetic purple kettle harbour'
REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Two schools with production-style password blocking switched on."""

    class SecurityConfig(Config):
        TESTING = True
        SECRET_KEY = 'security-review-test-key'
        SQLALCHEMY_DATABASE_URI = f'sqlite:///{tmp_path / "security.db"}'
        SQLALCHEMY_ENGINE_OPTIONS = {}
        WTF_CSRF_ENABLED = False
        DEMO_MODE = False
        BLOCK_PUBLISHED_PASSWORDS = True

    monkeypatch.setitem(config_by_name, 'security-review', SecurityConfig)
    # A few older tests swap in their own simplified user loader on the shared login manager.
    # Use the real one here (it signs out staff of inactive schools) and put theirs back afterwards.
    monkeypatch.setattr(login_manager, '_user_callback', load_user)
    monkeypatch.delenv('BOOTSTRAP_ADMIN_USERNAME', raising=False)
    monkeypatch.delenv('BOOTSTRAP_ADMIN_PASSWORD', raising=False)
    app = create_app('security-review')
    with app.app_context():
        db.create_all()
        year = AcademicYear(name='2026/27')
        a = School(name='Synth School A', slug='synth-a', current_academic_year=year)
        b = School(name='Synth School B', slug='synth-b', current_academic_year=year)
        demo = School(name='Demo School', slug='demo-school', current_academic_year=year, is_demo=True)
        users = {
            'owner': User(username='owner', role='executive_admin', is_active=True),
            'head': User(username='synthhead', role='school_admin', school=a, is_active=True),
            'deputy': User(username='synthdeputy', role='school_admin', school=a, is_active=True),
            'teacher': User(username='synthteacher', role='teacher', school=a, is_active=True),
            'old_admin': User(username='admin', role='school_admin', school=a, is_active=True),
            'demo_admin': User(username='demo_admin', role='school_admin', school=demo, is_active=True, is_demo=True),
        }
        passwords = {'owner': 'Owner123!', 'old_admin': 'admin123', 'demo_admin': 'demo123'}
        for key, user in users.items():
            user.set_password(passwords.get(key, STRONG))
        school_class = SchoolClass(name='Synth Oak', year_group=5, school=a, teacher=users['teacher'], is_active=True)
        db.session.add_all([year, a, b, demo, school_class, *users.values()])
        db.session.flush()
        pupil = Pupil(first_name="Synth');alert(1);//", last_name="O'Test", gender='Female',
                      school_class=school_class, school_id=a.id, is_active=True)
        db.session.add(pupil)
        db.session.commit()
        ids = {key: user.id for key, user in users.items()}
        ids.update(a=a.id, b=b.id, class_id=school_class.id, pupil=pupil.id)
    yield app, ids


def login_as(client, user_id):
    with client.session_transaction() as session:
        session['_user_id'] = str(user_id)
        session['_fresh'] = True


def sign_in(app, school_code, username, password):
    client = app.test_client()
    response = client.post('/auth/login', data={'school_code': school_code, 'username': username, 'password': password})
    return client, response


def signed_in(client):
    return client.get('/admin/users').status_code != 302


# --- Publicly known passwords -------------------------------------------------------------

def test_published_password_is_refused_even_though_it_is_correct(site):
    app, _ = site
    client, response = sign_in(app, 'synth-a', 'admin', 'admin123')
    assert response.status_code == 403
    assert 'appears in the public Class Compass code' in response.get_data(as_text=True)
    assert not signed_in(client)


def test_published_owner_password_is_refused_on_the_executive_login(site):
    app, _ = site
    client, response = sign_in(app, '', 'owner', 'Owner123!')
    assert response.status_code == 403
    assert client.get('/exec/schools').status_code == 302


def test_private_passwords_still_sign_in(site):
    app, _ = site
    client, response = sign_in(app, 'synth-a', 'synthhead', STRONG)
    assert response.status_code == 302
    assert signed_in(client)


def test_demo_password_only_works_while_demo_mode_is_on(site):
    app, _ = site
    _, response = sign_in(app, 'demo-school', 'demo_admin', 'demo123')
    assert response.status_code == 403
    app.config['DEMO_MODE'] = True
    client, response = sign_in(app, 'demo-school', 'demo_admin', 'demo123')
    assert response.status_code == 302
    assert signed_in(client)


def test_published_list_covers_every_default_in_the_repository():
    for expected in ('Owner123!', 'admin123', 'admin1234', 'teacher1234', 'demo123', 'password123', 'teacher1', 'teacher6'):
        assert expected in PUBLISHED_PASSWORDS


def test_production_blocks_published_passwords_but_local_development_does_not():
    assert config_by_name['production'].BLOCK_PUBLISHED_PASSWORDS is True
    assert config_by_name['development'].BLOCK_PUBLISHED_PASSWORDS is False


def test_owner_can_recover_a_published_executive_password_from_environment(site, monkeypatch):
    app, ids = site
    monkeypatch.setenv('BOOTSTRAP_ADMIN_USERNAME', 'owner')
    monkeypatch.setenv('BOOTSTRAP_ADMIN_PASSWORD', STRONG)
    bootstrap_admin_from_env(app)
    with app.app_context():
        owner = db.session.get(User, ids['owner'])
        assert owner.check_password(STRONG)
        assert not owner.check_password('Owner123!')
    _, response = sign_in(app, '', 'owner', STRONG)
    assert response.status_code == 302


def test_recovery_never_touches_an_executive_with_a_private_password(site, monkeypatch):
    app, ids = site
    with app.app_context():
        owner = db.session.get(User, ids['owner'])
        owner.set_password('my own private exec phrase')
        db.session.commit()
    monkeypatch.setenv('BOOTSTRAP_ADMIN_USERNAME', 'owner')
    monkeypatch.setenv('BOOTSTRAP_ADMIN_PASSWORD', STRONG)
    bootstrap_admin_from_env(app)
    with app.app_context():
        assert db.session.get(User, ids['owner']).check_password('my own private exec phrase')


def test_backfill_script_contains_no_owner_password(monkeypatch):
    source = (REPO / 'scripts' / 'backfill_multischool.py').read_text()
    assert 'Owner123!' not in source
    import importlib.util
    spec = importlib.util.spec_from_file_location('backfill_multischool', REPO / 'scripts' / 'backfill_multischool.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.delenv('BACKFILL_OWNER_PASSWORD', raising=False)
    with pytest.raises(SystemExit):
        module._owner_password_or_exit()
    monkeypatch.setenv('BACKFILL_OWNER_PASSWORD', STRONG)
    assert module._owner_password_or_exit() == STRONG


# --- Pupil names never run as code -------------------------------------------------------

def test_pupil_names_are_never_placed_inside_inline_javascript(site):
    app, ids = site
    client = app.test_client()
    login_as(client, ids['head'])
    for path in (f"/admin/classes/{ids['class_id']}", '/admin/pupils'):
        html = client.get(path).get_data(as_text=True)
        assert 'Synth&#39;);alert(1);//' in html, path
        for handler in re.findall(r'\son[a-z]+="([^"]*)"', html):
            assert 'Synth' not in handler and 'O&#39;Test' not in handler, (path, handler)
        assert re.search(r'data-confirm="[^"]*Synth&#39;\);alert\(1\);//', html), path


def test_confirm_handler_is_loaded_on_every_page():
    script = (REPO / 'app' / 'static' / 'js' / 'app.js').read_text()
    assert "closest('[data-confirm]')" in script


# --- Sessions, admin accounts and requests -----------------------------------------------

def test_deactivating_a_school_signs_out_staff_who_are_already_signed_in(site):
    app, ids = site
    client, response = sign_in(app, 'synth-a', 'synthteacher', STRONG)
    assert response.status_code == 302
    assert client.get('/teacher/maths').status_code == 200
    with app.app_context():
        db.session.get(School, ids['a']).is_active = False
        db.session.commit()
    response = client.get('/teacher/maths')
    assert response.status_code == 302
    assert '/auth/login' in response.headers['Location']


def test_archiving_a_school_signs_out_staff_too(site):
    app, ids = site
    client = app.test_client()
    login_as(client, ids['head'])
    assert client.get('/admin/users').status_code == 200
    with app.app_context():
        db.session.get(School, ids['a']).is_archived = True
        db.session.commit()
    assert client.get('/admin/users').status_code == 302


def test_school_admin_cannot_reset_rename_deactivate_or_delete_another_admin(site):
    app, ids = site
    with app.app_context():
        before = db.session.get(User, ids['deputy']).password_hash
    client = app.test_client()
    login_as(client, ids['head'])
    client.post(f"/admin/users/{ids['deputy']}/reset-password", data={'new_password': 'another synthetic phrase ok', 'confirm_password': 'another synthetic phrase ok'})
    client.post('/admin/users', data={'action': 'update', 'user_id': ids['deputy'], f"username_{ids['deputy']}": 'takenover', f"is_active_{ids['deputy']}": 'on'})
    client.post('/admin/users', data={'action': 'update', 'user_id': ids['deputy'], f"username_{ids['deputy']}": 'synthdeputy'})
    client.post('/admin/users', data={'action': 'delete', 'user_id': ids['deputy']})
    with app.app_context():
        deputy = db.session.get(User, ids['deputy'])
        assert deputy is not None
        assert deputy.password_hash == before
        assert deputy.username == 'synthdeputy'
        assert deputy.is_active is True
    page = client.get('/admin/users').get_data(as_text=True)
    assert f"/admin/users/{ids['deputy']}/reset-password" not in page


def test_school_admin_can_still_manage_teachers_and_class_links(site):
    app, ids = site
    client = app.test_client()
    login_as(client, ids['head'])
    response = client.post(f"/admin/users/{ids['teacher']}/reset-password", data={'new_password': 'another synthetic phrase ok', 'confirm_password': 'another synthetic phrase ok'})
    assert response.status_code == 302
    response = client.post('/admin/users', data={'action': 'update', 'user_id': ids['deputy'], f"username_{ids['deputy']}": 'synthdeputy', f"is_active_{ids['deputy']}": 'on', f"class_id_{ids['deputy']}": str(ids['class_id'])})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(User, ids['teacher']).check_password('another synthetic phrase ok')
        assert db.session.get(SchoolClass, ids['class_id']).teacher_id == ids['deputy']


def test_pupil_return_link_cannot_send_staff_to_another_site(site):
    app, ids = site
    client = app.test_client()
    login_as(client, ids['head'])
    response = client.post(f"/pupils/{ids['pupil']}/archive", data={'next': '//evil.example/phish', 'archive_reason': 'synthetic'})
    assert response.status_code == 302
    assert 'evil.example' not in response.headers['Location']


def test_very_large_requests_are_refused_before_they_are_read(site):
    app, _ = site
    response = app.test_client().post('/auth/login', data={'username': 'x', 'password': 'y' * (17 * 1024 * 1024)})
    assert response.status_code == 413
