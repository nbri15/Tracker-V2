"""Cover / PPA teacher account: Foundation subjects for every class, nothing else. Fictional data only."""
import pytest

from app.extensions import db
from app.models import AuditLog, FoundationResult, Pupil, SchoolClass, User

from test_assessment_reliability import login, world  # noqa: F401

YEAR = '2026/27'


@pytest.fixture()
def cover(world):  # noqa: F811
    app, ids = world
    with app.app_context():
        out = {}
        for key, school_id in (('a', ids['a']), ('b', ids['b'])):
            user = User(username=f'cover-{key}', role='cover', school_id=school_id, is_active=True)
            user.set_password('password123')
            db.session.add(user); out[key] = user
        birch = SchoolClass(name='Birch', year_group=3, school_id=ids['a'], is_active=True)
        seeds = SchoolClass(name='Seedlings', year_group=0, school_id=ids['a'], is_active=True)
        gone = SchoolClass(name='Gone', year_group=4, school_id=ids['a'], is_active=False)
        cedar = SchoolClass(name='Cedar', year_group=2, school_id=ids['b'], is_active=True)
        db.session.add_all([birch, seeds, gone, cedar]); db.session.flush()
        birch_pupil = Pupil(first_name='Bea', last_name='Synth', gender='Female', class_id=birch.id, school_id=ids['a'], is_active=True)
        db.session.add(birch_pupil); db.session.commit()
        ids = dict(ids, cover_a=out['a'].id, cover_b=out['b'].id, birch=birch.id, seeds=seeds.id, gone=gone.id,
                   cedar=cedar.id, birch_pupil=birch_pupil.id)
    return app, ids


def _client(app, user_id):
    client = app.test_client(); login(client, user_id); return client


def test_cover_account_lands_on_the_class_list(cover):
    app, ids = cover
    response = _client(app, ids['cover_a']).get('/dashboard')
    assert response.status_code == 302 and response.headers['Location'].endswith('/cover/')


def test_class_list_has_every_active_class_in_own_school_only(cover):
    app, ids = cover
    page = _client(app, ids['cover_a']).get('/cover/').get_data(as_text=True)
    assert 'Oak' in page and 'Birch' in page
    assert 'Seedlings' not in page and 'Gone' not in page, 'Reception and archived classes are left out'
    assert 'Cedar' not in page, "another school's class must never show"
    assert 'Foundation classes' in page and 'Interventions' not in page and '/pupils' not in page


def test_cover_can_enter_and_save_one_subject_for_any_class(cover):
    app, ids = cover
    client = _client(app, ids['cover_a'])
    for class_id, pupil_ids in ((ids['ca'], ids['pupils']), (ids['birch'], [ids['birch_pupil']])):
        url = f'/cover/foundation/{class_id}'
        page = client.get(url, query_string={'academic_year': YEAR}).get_data(as_text=True)
        assert 'name="save_subject" value="music"' in page and 'All classes' in page
        assert 'href="/teacher/maths' not in page
        data = {'academic_year': YEAR, 'half_term': 'autumn_1', 'save_subject': 'music',
                **{f'judgement_{p}_music': 'Exceeding' for p in pupil_ids}, **{f'judgement_{p}_art': 'Exceeding' for p in pupil_ids}}
        assert client.post(url, data=data).status_code == 302
        with app.app_context():
            rows = FoundationResult.query.filter(FoundationResult.pupil_id.in_(pupil_ids)).all()
            assert {r.subject for r in rows} == {'music'} and {r.judgement for r in rows} == {'Exceeding'}


def test_cover_cannot_reach_another_schools_class(cover):
    app, ids = cover
    client = _client(app, ids['cover_a'])
    assert client.get(f'/cover/foundation/{ids["cb"]}').status_code == 404
    assert client.get(f'/cover/foundation/{ids["cedar"]}').status_code == 404
    other = ids['other_pupil']
    client.post(f'/cover/foundation/{ids["cb"]}', data={'academic_year': YEAR, 'half_term': 'autumn_1', 'save_subject': 'music', f'judgement_{other}_music': 'Exceeding'})
    with app.app_context():
        assert FoundationResult.query.filter_by(pupil_id=other).count() == 0


def test_reception_and_archived_classes_are_not_openable(cover):
    app, ids = cover
    client = _client(app, ids['cover_a'])
    assert client.get(f'/cover/foundation/{ids["seeds"]}').status_code == 404
    assert client.get(f'/cover/foundation/{ids["gone"]}').status_code == 404


@pytest.mark.parametrize('url', ['/teacher/maths', '/teacher/foundation', '/teacher/interventions', '/pupils', '/dashboard/teacher',
                                 '/dashboard/admin', '/admin/users', '/admin/classes', '/sats/simple', '/class/year-overview'])
def test_every_other_page_is_closed_to_cover(cover, url):
    app, ids = cover
    response = _client(app, ids['cover_a']).get(url)
    assert response.status_code in (302, 403)
    if response.status_code == 302:
        assert response.headers['Location'].endswith('/cover/')


def test_cover_cannot_post_to_other_pages(cover):
    app, ids = cover
    client = _client(app, ids['cover_a'])
    assert client.post('/api/sats/simple/quick-save', json={}).status_code == 403
    assert client.post('/teacher/foundation', data={'save_subject': 'music'}).status_code == 403
    assert client.post('/admin/users', data={'action': 'create', 'username': 'x', 'password': 'Xx12345678!'}).status_code == 403


def test_teachers_and_admins_cannot_use_the_cover_pages(cover):
    app, ids = cover
    for user_id in (ids['teacher'], ids['admin']):
        assert _client(app, user_id).get('/cover/').status_code == 403
        assert _client(app, user_id).get(f'/cover/foundation/{ids["ca"]}').status_code == 403


def test_class_teacher_foundation_page_still_works(cover):
    app, ids = cover
    client = _client(app, ids['teacher'])
    page = client.get('/teacher/foundation', query_string={'academic_year': YEAR}).get_data(as_text=True)
    assert 'name="save_subject" value="music"' in page and 'All classes' not in page and '/teacher/maths' in page


def test_admin_can_create_a_cover_account(cover):
    app, ids = cover
    admin = _client(app, ids['admin'])
    response = admin.post('/admin/users', data={'action': 'create', 'username': 'ppa-synth', 'password': 'Quiet-Meadow-4821',
                                                'account_type': 'cover', 'class_id': str(ids['ca'])})
    assert response.status_code == 302
    with app.app_context():
        user = User.query.filter_by(username='ppa-synth').one()
        assert user.role == 'cover' and user.school_id == ids['a']
        assert SchoolClass.query.filter_by(teacher_id=user.id).count() == 0, 'cover accounts are not tied to a class'
        assert AuditLog.query.filter_by(action='cover_account_created', school_id=ids['a']).count() == 1
    assert 'Cover / PPA teacher' in admin.get('/admin/users').get_data(as_text=True)


def test_bad_account_type_is_refused(cover):
    app, ids = cover
    _client(app, ids['admin']).post('/admin/users', data={'action': 'create', 'username': 'sneaky', 'password': 'Quiet-Meadow-4821', 'account_type': 'school_admin'})
    with app.app_context():
        assert User.query.filter_by(username='sneaky').count() == 0
