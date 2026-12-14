"""Phonics tests (columns): first save, hiding, removing and school separation. Synthetic data only."""
import re

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    AcademicYear, PhonicsScore, PhonicsTestColumn, Pupil, School, SchoolClass, TimesTableScore, TimesTableTestColumn, User,
)
from config import Config, config_by_name

YEAR = '2026/27'


@pytest.fixture
def site(tmp_path, monkeypatch):
    class PhonicsConfig(Config):
        TESTING = True
        SECRET_KEY = 'phonics-test-key'
        SQLALCHEMY_DATABASE_URI = f'sqlite:///{tmp_path / "phonics.db"}'
        SQLALCHEMY_ENGINE_OPTIONS = {}
        WTF_CSRF_ENABLED = False
        DEMO_MODE = False

    monkeypatch.setitem(config_by_name, 'phonics-tests', PhonicsConfig)
    app = create_app('phonics-tests')
    with app.app_context():
        db.create_all()
        year = AcademicYear(name=YEAR)
        db.session.add(year)
        ids = {}
        for tag in ('a', 'b'):
            school = School(name=f'Synth School {tag.upper()}', slug=f'synth-{tag}', current_academic_year=year)
            teacher = User(username=f'y1teacher{tag}', role='teacher', school=school, is_active=True)
            admin = User(username=f'admin{tag}', role='school_admin', school=school, is_active=True)
            y4teacher = User(username=f'y4teacher{tag}', role='teacher', school=school, is_active=True)
            for user in (teacher, admin, y4teacher):
                user.set_password('synthetic long words here')
            year1 = SchoolClass(name=f'Synth Year 1 {tag}', year_group=1, school=school, teacher=teacher, is_active=True)
            year4 = SchoolClass(name=f'Synth Year 4 {tag}', year_group=4, school=school, teacher=y4teacher, is_active=True)
            db.session.add_all([school, teacher, admin, y4teacher, year1, year4])
            db.session.flush()
            pupils = []
            for n, cls in enumerate((year1, year1, year4, year4)):
                pupil = Pupil(first_name=f'Synth{n}', last_name=f'Test{tag}', gender='Female', school_class=cls, school_id=school.id, is_active=True)
                db.session.add(pupil)
                pupils.append(pupil)
            db.session.flush()
            ids[tag] = {
                'school': school.id, 'teacher': teacher.id, 'admin': admin.id, 'y4teacher': y4teacher.id,
                'class': year1.id, 'pupils': [p.id for p in pupils[:2]], 'y4pupils': [p.id for p in pupils[2:]],
            }
        db.session.commit()
    yield app, ids


def as_user(app, user_id):
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = str(user_id)
        session['_fresh'] = True
    return client


def page_form(html, action):
    """Return the hidden fields and inputs of the form with this action, as the browser would send them."""
    for form in re.findall(r'<form method="post"[^>]*>(.*?)</form>', html, re.S):
        if f'name="action" value="{action}"' in form:
            data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form))
            for name, value in re.findall(r'<input type="(?:text|number)"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', form):
                data[name] = value
            for tag in re.findall(r'<input class="form-check-input[^"]*" type="checkbox"[^>]*>', form):
                name = re.search(r'name="([^"]+)"', tag).group(1)
                if 'checked' in tag:
                    data[name] = 'on'
            return data
    raise AssertionError(f'no {action} form on page')


def stored_tests(app, school_id, year_group=1):
    with app.app_context():
        return [(c.id, c.name, c.is_active) for c in PhonicsTestColumn.query.filter_by(school_id=school_id, year_group=year_group).order_by(PhonicsTestColumn.display_order, PhonicsTestColumn.id)]


def scores_for(app, pupil_ids):
    with app.app_context():
        return {(s.pupil_id, s.phonics_test_column_id): s.score for s in PhonicsScore.query.filter(PhonicsScore.pupil_id.in_(pupil_ids))}


# --- The reported bug: the first save lost every score ------------------------------------------

def test_opening_the_page_saves_the_default_tests_so_the_first_save_matches(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    html = client.get('/teacher/phonics').get_data(as_text=True)
    stored = stored_tests(app, ids['a']['school'])
    assert [name for _, name, _ in stored] == ['Test 1', 'Test 2', 'Test 3', 'Test 4']
    shown_ids = {int(cid) for cid in re.findall(r'name="score_\d+_(\d+)"', html)}
    assert shown_ids == {cid for cid, _, _ in stored}


def test_first_ever_save_keeps_every_score(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_scores')
    score_fields = [key for key in data if key.startswith('score_')]
    assert len(score_fields) == 8
    data.update({key: '32' for key in score_fields})
    response = client.post('/teacher/phonics', data=data)
    assert response.status_code == 302
    assert len([v for v in scores_for(app, ids['a']['pupils']).values() if v == 32]) == 8


def test_saving_tests_first_does_not_switch_every_test_off(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_columns')
    first = stored_tests(app, ids['a']['school'])[0][0]
    data.pop(f'is_active_{stored_tests(app, ids["a"]["school"])[3][0]}')  # stop using Test 4
    client.post('/teacher/phonics', data=data)
    assert [active for _, _, active in stored_tests(app, ids['a']['school'])] == [True, True, True, False]
    assert client.get('/teacher/phonics').status_code == 200
    assert first == stored_tests(app, ids['a']['school'])[0][0]


# --- Hiding tests ---------------------------------------------------------------------------------

def test_page_loads_when_old_data_has_every_test_switched_off(site):
    """Before this fix, switching every test off crashed the page for good (it re-created Test 1 to 4)."""
    app, ids = site
    as_user(app, ids['a']['teacher']).get('/teacher/phonics')
    with app.app_context():
        PhonicsTestColumn.query.filter_by(school_id=ids['a']['school']).update({'is_active': False})
        db.session.commit()
    client = as_user(app, ids['a']['teacher'])
    response = client.get('/teacher/phonics')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'No tests are in use' in html
    assert len(stored_tests(app, ids['a']['school'])) == 4
    data = page_form(html, 'save_columns')
    data[f'is_active_{stored_tests(app, ids["a"]["school"])[0][0]}'] = 'on'
    client.post('/teacher/phonics', data=data)
    assert [active for _, _, active in stored_tests(app, ids['a']['school'])] == [True, False, False, False]


def test_switching_every_test_off_is_refused_with_a_message(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_columns')
    for key in [k for k in data if k.startswith('is_active_')]:
        data.pop(key)
    response = client.post('/teacher/phonics', data=data, follow_redirects=True)
    assert 'Keep at least one test in use' in response.get_data(as_text=True)
    assert all(active for _, _, active in stored_tests(app, ids['a']['school']))


def test_hidden_test_keeps_its_scores_and_they_come_back(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_scores')
    data.update({key: '35' for key in data if key.startswith('score_')})
    client.post('/teacher/phonics', data=data)
    test2 = stored_tests(app, ids['a']['school'])[1][0]

    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_columns')
    data.pop(f'is_active_{test2}')
    client.post('/teacher/phonics', data=data)
    html = client.get('/teacher/phonics').get_data(as_text=True)
    assert f'_{test2}"' not in ''.join(re.findall(r'name="score_\d+_\d+"', html))

    data = page_form(html, 'save_scores')
    data.update({key: '20' for key in data if key.startswith('score_')})
    client.post('/teacher/phonics', data=data)
    kept = {k: v for k, v in scores_for(app, ids['a']['pupils']).items() if k[1] == test2}
    assert list(kept.values()) == [35, 35]

    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_columns')
    data[f'is_active_{test2}'] = 'on'
    client.post('/teacher/phonics', data=data)
    assert 'value="35"' in client.get('/teacher/phonics').get_data(as_text=True)


# --- Removing tests -------------------------------------------------------------------------------

def test_remove_deletes_a_test_with_no_scores(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    client.get('/teacher/phonics')
    test4 = stored_tests(app, ids['a']['school'])[3][0]
    response = client.post('/teacher/phonics', data={'action': 'remove_column', 'column_id': test4, 'academic_year': YEAR}, follow_redirects=True)
    assert 'Removed Test 4' in response.get_data(as_text=True)
    assert [name for _, name, _ in stored_tests(app, ids['a']['school'])] == ['Test 1', 'Test 2', 'Test 3']


def test_remove_hides_a_test_that_has_scores(site):
    app, ids = site
    client = as_user(app, ids['a']['admin'])
    url = f"/admin/classes/{ids['a']['class']}/phonics"
    data = page_form(client.get(url).get_data(as_text=True), 'save_scores')
    test1 = stored_tests(app, ids['a']['school'])[0][0]
    data[f"score_{ids['a']['pupils'][0]}_{test1}"] = '38'
    client.post(url, data=data)
    response = client.post(url, data={'action': 'remove_column', 'column_id': test1, 'academic_year': YEAR}, follow_redirects=True)
    assert 'hidden rather than deleted' in response.get_data(as_text=True)
    assert stored_tests(app, ids['a']['school'])[0] == (test1, 'Test 1', False)
    assert scores_for(app, ids['a']['pupils'])[(ids['a']['pupils'][0], test1)] == 38


def test_the_last_test_in_use_cannot_be_removed(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    client.get('/teacher/phonics')
    columns = stored_tests(app, ids['a']['school'])
    for cid, _, _ in columns[1:]:
        client.post('/teacher/phonics', data={'action': 'remove_column', 'column_id': cid, 'academic_year': YEAR})
    response = client.post('/teacher/phonics', data={'action': 'remove_column', 'column_id': columns[0][0], 'academic_year': YEAR}, follow_redirects=True)
    assert 'Keep at least one test in use' in response.get_data(as_text=True)
    assert stored_tests(app, ids['a']['school']) == [columns[0]]


def test_another_school_cannot_remove_or_change_these_tests(site):
    app, ids = site
    as_user(app, ids['a']['teacher']).get('/teacher/phonics')
    before = stored_tests(app, ids['a']['school'])
    other_teacher = as_user(app, ids['b']['teacher'])
    other_admin = as_user(app, ids['b']['admin'])
    for cid, _, _ in before:
        other_teacher.post('/teacher/phonics', data={'action': 'remove_column', 'column_id': cid, 'academic_year': YEAR})
        other_admin.post(f"/admin/classes/{ids['b']['class']}/phonics", data={'action': 'remove_column', 'column_id': cid, 'academic_year': YEAR})
        other_teacher.post('/teacher/phonics', data={'action': 'save_columns', f'column_name_{cid}': 'Taken', 'academic_year': YEAR})
    assert stored_tests(app, ids['a']['school']) == before
    assert as_user(app, ids['b']['admin']).get(f"/admin/classes/{ids['a']['class']}/phonics").status_code in {302, 403, 404}


def test_duplicate_test_names_give_a_message_not_an_error(site):
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_columns')
    test1, test2 = (cid for cid, _, _ in stored_tests(app, ids['a']['school'])[:2])
    data[f'column_name_{test2}'] = 'test 1'
    response = client.post('/teacher/phonics', data=data, follow_redirects=True)
    assert response.status_code == 200
    assert 'Give each test a different name' in response.get_data(as_text=True)
    response = client.post('/teacher/phonics', data={'action': 'add_column', 'new_column_name': 'Test 2', 'academic_year': YEAR}, follow_redirects=True)
    assert 'already a test called' in response.get_data(as_text=True)
    assert len(stored_tests(app, ids['a']['school'])) == 4


def test_scores_not_on_the_submitted_page_are_left_alone(site):
    """A test added by another teacher after this page was opened must not be blanked."""
    app, ids = site
    client = as_user(app, ids['a']['teacher'])
    stale_form = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_scores')
    client.post('/teacher/phonics', data={'action': 'add_column', 'new_column_name': 'Synth Extra', 'academic_year': YEAR})
    extra = [cid for cid, name, _ in stored_tests(app, ids['a']['school']) if name == 'Synth Extra'][0]
    data = page_form(client.get('/teacher/phonics').get_data(as_text=True), 'save_scores')
    data[f"score_{ids['a']['pupils'][0]}_{extra}"] = '30'
    client.post('/teacher/phonics', data=data)
    client.post('/teacher/phonics', data=stale_form)
    assert scores_for(app, ids['a']['pupils'])[(ids['a']['pupils'][0], extra)] == 30


def test_remove_button_asks_first_without_inline_script(site):
    app, ids = site
    html = as_user(app, ids['a']['teacher']).get('/teacher/phonics').get_data(as_text=True)
    assert re.search(r'<button type="submit" form="phonics-remove-test" name="column_id" value="\d+"[^>]*data-confirm="Remove Test 1', html)
    assert not re.search(r'\son(click|submit)="[^"]*Test 1', html)


# --- Times tables had the same first-save problem ----------------------------------------------------

def test_times_tables_default_tests_are_saved_when_the_page_opens(site):
    app, ids = site
    client = as_user(app, ids['a']['y4teacher'])
    html = client.get('/teacher/times_tables').get_data(as_text=True)
    with app.app_context():
        stored = {c.id for c in TimesTableTestColumn.query.filter_by(school_id=ids['a']['school'])}
    assert len(stored) == 4
    assert {int(cid) for cid in re.findall(r'name="score_\d+_(\d+)"', html)} <= stored


def test_times_tables_hidden_test_keeps_its_scores(site):
    app, ids = site
    client = as_user(app, ids['a']['y4teacher'])
    data = page_form(client.get('/teacher/times_tables').get_data(as_text=True), 'save_scores')
    data.update({key: '22' for key in data if key.startswith('score_')})
    client.post('/teacher/times_tables', data=data)
    data = page_form(client.get('/teacher/times_tables').get_data(as_text=True), 'save_columns')
    with app.app_context():
        test2 = TimesTableTestColumn.query.filter_by(school_id=ids['a']['school']).order_by(TimesTableTestColumn.display_order).all()[1].id
    data.pop(f'is_active_{test2}')
    client.post('/teacher/times_tables', data=data)
    data = page_form(client.get('/teacher/times_tables').get_data(as_text=True), 'save_scores')
    data.update({key: '10' for key in data if key.startswith('score_')})
    client.post('/teacher/times_tables', data=data)
    with app.app_context():
        kept = [s.score for s in TimesTableScore.query.filter_by(times_table_test_column_id=test2)]
    assert kept == [22, 22]
