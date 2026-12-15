"""Foundation subject menu, Not assessed, and PE 1 / PE 2. Teacher feedback, Dec 2026. Synthetic data only."""
import re

from app.extensions import db
from app.models import FoundationResult, FoundationSubjectPlan, SchoolClass
from app.services.foundation import FOUNDATION_SUBJECTS

from test_assessment_reliability import login, world  # noqa: F401  (world is a shared fixture)

YEAR = '2026/27'
URL = '/teacher/foundation'
ALL_KEYS = [key for key, _label in FOUNDATION_SUBJECTS]


def page(client, half_term='autumn_1', url=URL, **extra):
    return client.get(url, query_string={'academic_year': YEAR, 'half_term': half_term, **extra}).get_data(as_text=True)


def boxes(html):
    """Subject keys that have a judgement box on the page."""
    return sorted({m for m in re.findall(r'name="judgement_\d+_([a-z_0-9]+)"', html)})


def ticked(html):
    return sorted(re.findall(r'name="subjects" value="([a-z_0-9]+)"[^>]*checked', html))


def save_menu(client, keys, half_term='autumn_1', url=URL, **extra):
    return client.post(url, data={'action': 'save_subjects', 'academic_year': YEAR, 'half_term': half_term, 'subjects': keys, **extra}, follow_redirects=True)


def save_all(client, ids, judgement='On Track', half_term='autumn_1', keys=ALL_KEYS):
    form = {'academic_year': YEAR, 'half_term': half_term}
    form.update({f'judgement_{pid}_{key}': judgement for pid in ids['pupils'] for key in keys})
    return client.post(URL, data=form)


def set_year_group(app, class_id, year_group):
    with app.app_context():
        db.session.get(SchoolClass, class_id).year_group = year_group
        db.session.commit()


def records(app, **filters):
    with app.app_context():
        return [(r.pupil_id, r.subject, r.judgement) for r in FoundationResult.query.filter_by(**filters).order_by(FoundationResult.id)]


# --- Subject menu ---------------------------------------------------------------------------------

def test_every_subject_is_ticked_to_start_with_in_key_stage_2(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    html = page(client)
    assert ticked(html) == sorted(ALL_KEYS)
    assert boxes(html) == sorted(ALL_KEYS)
    assert 'Suggested subjects' in html


def test_key_stage_1_starts_without_french(world):  # noqa: F811
    app, ids = world
    set_year_group(app, ids['ca'], 1)
    client = app.test_client(); login(client, ids['teacher'])
    html = page(client)
    assert 'french' not in ticked(html)
    assert 'french' not in boxes(html)
    save_all(client, ids, keys=[key for key in ALL_KEYS if key != 'french'])
    assert not [r for r in records(app) if r[1] == 'french']


def test_unticked_subjects_disappear_and_are_never_saved_or_counted(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    keep = ['re', 'science', 'pe', 'pe_2']
    response = save_menu(client, keep)
    assert 'Subjects for this half term saved' in response.get_data(as_text=True)
    html = page(client)
    assert boxes(html) == sorted(keep)
    assert ticked(html) == sorted(keep)
    # The browser only sends the boxes on the page; even a hand-made form can't save hidden subjects.
    save_all(client, ids)
    assert sorted({r[1] for r in records(app)}) == sorted(keep)
    missing = re.search(r'Missing</div><div class="h5 mb-0 text-secondary">(\d+)<', page(client)).group(1)
    assert missing == '0'


def test_unticking_clears_judgements_already_saved_this_half_term_but_keeps_notes(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    save_all(client, ids, 'On Track')
    with app.app_context():
        record = FoundationResult.query.filter_by(pupil_id=ids['pupils'][0], subject='history', half_term='autumn_1').one()
        record.note = 'Synth note'
        db.session.add(FoundationResult(pupil_id=ids['pupils'][0], school_id=ids['a'], academic_year=YEAR,
                                        half_term='autumn_2', subject='history', judgement='Exceeding'))
        db.session.commit()
    response = save_menu(client, [key for key in ALL_KEYS if key not in ('history', 'french')])
    assert 'Judgements for History, French were cleared' in response.get_data(as_text=True)
    remaining = records(app, half_term='autumn_1', subject='history')
    assert remaining == [(ids['pupils'][0], 'history', None)]  # note kept, judgement cleared
    assert records(app, half_term='autumn_2', subject='history') == [(ids['pupils'][0], 'history', 'Exceeding')]
    assert not records(app, half_term='autumn_1', subject='french')


def test_next_half_term_starts_with_the_same_ticks(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    save_menu(client, ['re', 'science', 'history', 'pe', 'pe_2'])
    html = page(client, 'autumn_2')
    assert ticked(html) == sorted(['re', 'science', 'history', 'pe', 'pe_2'])
    assert 'Ticked the same as Autumn 1' in html
    save_menu(client, ['re', 'science', 'geography', 'pe', 'pe_2'], half_term='autumn_2')
    assert 'history' in ticked(page(client, 'autumn_1'))  # earlier half term unchanged
    assert ticked(page(client, 'spring_1')) == sorted(['re', 'science', 'geography', 'pe', 'pe_2'])


def test_subjects_with_saved_judgements_are_never_hidden_silently(world):  # noqa: F811
    """A KS1 class that saved French before this change still sees it, so it can untick and clear it."""
    app, ids = world
    set_year_group(app, ids['ca'], 2)
    with app.app_context():
        db.session.add(FoundationResult(pupil_id=ids['pupils'][0], school_id=ids['a'], academic_year=YEAR,
                                        half_term='autumn_1', subject='french', judgement='On Track'))
        db.session.commit()
    client = app.test_client(); login(client, ids['teacher'])
    assert 'french' in boxes(page(client))
    assert 'french' not in boxes(page(client, 'autumn_2'))


def test_admin_menu_saves_for_the_chosen_class(world):  # noqa: F811
    app, ids = world
    with app.app_context():
        extra = SchoolClass(name='Synth Ash', year_group=3, school_id=ids['a'], is_active=True)
        db.session.add(extra); db.session.commit()
        extra_id = extra.id
    client = app.test_client(); login(client, ids['admin'])
    save_menu(client, ['art', 'music'], url='/admin/foundation', class_id=extra_id)
    with app.app_context():
        plans = [(p.class_id, p.subjects) for p in FoundationSubjectPlan.query.all()]
    assert plans == [(extra_id, 'art,music')]
    assert ticked(page(client, url='/admin/foundation', class_id=extra_id)) == ['art', 'music']


def test_another_school_cannot_see_or_change_this_schools_menu(world):  # noqa: F811
    app, ids = world
    teacher = app.test_client(); login(teacher, ids['teacher'])
    save_menu(teacher, ['re', 'science'])
    save_all(teacher, ids, 'Exceeding', keys=['re', 'science'])
    other = app.test_client(); login(other, ids['other'])
    # Their own class still gets the normal starting ticks: School A's menu does not leak across.
    assert ticked(page(other)) == sorted(ALL_KEYS)
    save_menu(other, [], class_id=ids['ca'])
    with app.app_context():
        mine = FoundationSubjectPlan.query.filter_by(class_id=ids['ca']).one()
        assert mine.subjects == 're,science'
        theirs = FoundationSubjectPlan.query.filter_by(class_id=ids['cb']).one()
        assert theirs.school_id == ids['b']
    assert len(records(app, subject='re')) == 2
    assert 'Synth' not in page(other) and 'Alice' not in page(other)


def test_an_empty_class_with_a_menu_can_still_be_deleted(world):  # noqa: F811
    app, ids = world
    with app.app_context():
        empty = SchoolClass(name='Synth Empty', year_group=4, school_id=ids['a'], is_active=True)
        db.session.add(empty); db.session.commit()
        empty_id = empty.id
    client = app.test_client(); login(client, ids['admin'])
    save_menu(client, ['art'], url='/admin/foundation', class_id=empty_id)
    client.post('/admin/classes', data={'action': 'delete_class', 'class_id': empty_id})
    with app.app_context():
        assert db.session.get(SchoolClass, empty_id) is None
        assert FoundationSubjectPlan.query.filter_by(class_id=empty_id).count() == 0


# --- PE 1 and PE 2 ---------------------------------------------------------------------------------

def test_pe_has_two_separate_columns(world):  # noqa: F811
    app, ids = world
    assert dict(FOUNDATION_SUBJECTS)['pe'] == 'PE 1'
    assert dict(FOUNDATION_SUBJECTS)['pe_2'] == 'PE 2'
    client = app.test_client(); login(client, ids['teacher'])
    html = page(client)
    assert '>PE 1<' in html and '>PE 2<' in html
    form = {'academic_year': YEAR, 'half_term': 'autumn_1',
            f'judgement_{ids["pupils"][0]}_pe': 'Exceeding', f'judgement_{ids["pupils"][0]}_pe_2': 'Working Towards'}
    client.post(URL, data=form)
    assert sorted(records(app, pupil_id=ids['pupils'][0])) == [
        (ids['pupils'][0], 'pe', 'Exceeding'), (ids['pupils'][0], 'pe_2', 'Working Towards')]


def test_existing_pe_judgements_show_as_pe_1(world):  # noqa: F811
    app, ids = world
    with app.app_context():
        db.session.add(FoundationResult(pupil_id=ids['pupils'][0], school_id=ids['a'], academic_year=YEAR,
                                        half_term='autumn_1', subject='pe', judgement='Exceeding'))
        db.session.commit()
    client = app.test_client(); login(client, ids['teacher'])
    profile = client.get(f'/pupils/{ids["pupils"][0]}', query_string={'academic_year': YEAR}).get_data(as_text=True)
    assert 'PE 1: Exceeding' in profile


# --- Saved records belong to the right school -------------------------------------------------------

def test_new_judgements_are_tagged_with_the_pupils_school(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    save_all(client, ids, keys=['art'])
    with app.app_context():
        assert {r.school_id for r in FoundationResult.query.all()} == {ids['a']}
