"""Every admin in a school sees the same data, whatever demo setting their account was created with.

Feedback (Dec 2026): an admin created through Executive > school > Create admin could not see the school's
results. Their account copied the school's Demo tick, which did not match the school's existing data, and
classes/pupils were filtered by each person's own demo flag. Synthetic data only.
"""
import pytest

from app import create_app
from app.extensions import db
from app.models import AcademicYear, Pupil, School, SchoolClass, SubjectResult, User
from config import Config, config_by_name

YEAR = '2026/27'
PAGES = ['/admin/pupils', '/admin/class-year-overview', '/pupils', '/admin/reports/class-overview']


@pytest.fixture(params=['school_ticked_demo', 'old_data_flagged_demo'])
def site(request, tmp_path, monkeypatch):
    class VisibilityConfig(Config):
        TESTING = True
        SECRET_KEY = 'visibility-test-key'
        SQLALCHEMY_DATABASE_URI = f'sqlite:///{tmp_path / "visibility.db"}'
        SQLALCHEMY_ENGINE_OPTIONS = {}
        WTF_CSRF_ENABLED = False
        DEMO_MODE = False

    monkeypatch.setitem(config_by_name, 'visibility', VisibilityConfig)
    app = create_app('visibility')
    with app.app_context():
        db.create_all()
        year = AcademicYear.query.filter_by(name=YEAR).first() or AcademicYear(name=YEAR)
        a = School(name='Synth School A', slug='synth-a', current_academic_year=year)
        b = School(name='Synth School B', slug='synth-b', current_academic_year=year)
        owner = User(username='synthowner', role='executive_admin', is_active=True)
        original = User(username='synthoriginal', role='school_admin', legacy_is_admin=True, school=a, is_active=True)
        teacher = User(username='synthteacher', role='teacher', school=a, is_active=True)
        other_admin = User(username='synthotheradmin', role='school_admin', legacy_is_admin=True, school=b, is_active=True)
        for user in (owner, original, teacher, other_admin):
            user.set_password('synthetic purple kettle harbour')
        cls_a = SchoolClass(name='Synth Year 5', year_group=5, school=a, teacher=teacher, is_active=True)
        cls_b = SchoolClass(name='Synth Other Class', year_group=5, school=b, teacher=None, is_active=True)
        db.session.add_all([year, a, b, owner, original, teacher, other_admin, cls_a, cls_b])
        db.session.flush()
        for first, cls, school in (('Zebedee', cls_a, a), ('Quentin', cls_b, b)):
            pupil = Pupil(first_name=first, last_name='Synthson', gender='Female', school_class=cls, school_id=school.id, is_active=True)
            db.session.add(pupil)
            db.session.flush()
            db.session.add(SubjectResult(school_id=school.id, pupil_id=pupil.id, subject='maths', term='autumn',
                                         academic_year=YEAR, paper_1_score=37, paper_2_score=37))
        if request.param == 'school_ticked_demo':
            a.is_demo = True  # the Demo tick was set after the school's data and first admin existed
        else:
            original.is_demo = teacher.is_demo = cls_a.is_demo = True  # older rows carry the demo flag
            Pupil.query.filter_by(school_id=a.id).update({'is_demo': True})
        db.session.commit()
        ids = {'a': a.id, 'b': b.id, 'owner': owner.id, 'original': original.id, 'teacher': teacher.id,
               'other_admin': other_admin.id, 'class_a': cls_a.id, 'class_b': cls_b.id}
    yield app, ids


def as_user(app, user_id):
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = str(user_id)
        session['_fresh'] = True
    return client


def create_admin_from_executive(app, ids):
    response = as_user(app, ids['owner']).post(f"/exec/schools/{ids['a']}/create-admin",
                                               data={'username': 'synthnewadmin', 'password': 'synthetic purple kettle harbour'})
    assert response.status_code == 302
    with app.app_context():
        return User.query.filter_by(username='synthnewadmin').one().id


def text(client, path):
    return client.get(path).get_data().decode('utf-8', 'replace')


def test_new_admin_sees_the_same_classes_pupils_and_results_as_the_original_admin(site):
    app, ids = site
    new_admin = create_admin_from_executive(app, ids)
    original, new = as_user(app, ids['original']), as_user(app, new_admin)
    for path in PAGES + [f"/admin/classes/{ids['class_a']}"]:
        seen_by_original, seen_by_new = text(original, path), text(new, path)
        assert seen_by_original.count('Zebedee') == seen_by_new.count('Zebedee') > 0, path
    assert 'Synth Year 5' in text(new, '/admin/classes')
    assert '37' in text(new, f"/admin/classes/{ids['class_a']}")


def test_work_by_either_admin_is_visible_to_the_other(site):
    app, ids = site
    new_admin = create_admin_from_executive(app, ids)
    as_user(app, new_admin).post('/admin/classes', data={'action': 'create_class', 'name': 'Synth New Class', 'year_group': '3'})
    assert 'Synth New Class' in text(as_user(app, ids['original']), '/admin/classes')


def test_demo_restrictions_are_the_same_for_everyone_in_a_school(site):
    app, ids = site
    new_admin = create_admin_from_executive(app, ids)
    original_page = text(as_user(app, ids['original']), '/admin/pupils')
    new_page = text(as_user(app, new_admin), '/admin/pupils')
    assert ('Demo Mode' in original_page) == ('Demo Mode' in new_page)


def test_teacher_still_sees_every_pupil_in_their_class(site):
    app, ids = site
    with app.app_context():
        db.session.add(Pupil(first_name='Yara', last_name='Synthson', gender='Female', class_id=ids['class_a'],
                             school_id=ids['a'], is_active=True, is_demo=False))
        db.session.commit()
    page = text(as_user(app, ids['teacher']), '/teacher/maths')
    assert 'Zebedee' in page and 'Yara' in page


def test_schools_stay_separate(site):
    app, ids = site
    new_admin = create_admin_from_executive(app, ids)
    for user_id in (new_admin, ids['original']):
        client = as_user(app, user_id)
        for path in PAGES:
            assert 'Quentin' not in text(client, path), (user_id, path)
        assert client.get(f"/admin/classes/{ids['class_b']}").status_code in {302, 403, 404}
    other = as_user(app, ids['other_admin'])
    for path in PAGES:
        assert 'Zebedee' not in text(other, path), path


def test_setup_checklist_flags_a_school_ticked_as_demo(site):
    app, ids = site
    page = text(as_user(app, ids['original']), '/admin/setup-checklist')
    assert 'School is not marked as a demo school' in page
