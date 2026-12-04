"""Foundation tracker: Music, French and Computing, and boxes that start at On Track. Fictional data only."""
import re

from app.extensions import db
from app.models import FoundationResult
from app.services.foundation import FOUNDATION_DEFAULT_JUDGEMENT, FOUNDATION_SUBJECTS

from test_assessment_reliability import login, world  # noqa: F401  (world is a shared fixture)

YEAR = '2026/27'
URL = '/teacher/foundation'


def _page(client, half_term='autumn_1'):
    return client.get(URL, query_string={'academic_year': YEAR, 'half_term': half_term}).get_data(as_text=True)


def _select(page, pupil_id, subject):
    match = re.search(rf'<select name="judgement_{pupil_id}_{subject}"[^>]*>(.*?)</select>', page, re.S)
    assert match, f'no box for pupil {pupil_id} / {subject}'
    return match.group(0), match.group(1)


def _selected(page, pupil_id, subject):
    _, options = _select(page, pupil_id, subject)
    chosen = re.findall(r'<option value="([^"]*)"\s+selected', options)
    assert len(chosen) == 1, chosen
    return chosen[0]


def _form_for_everyone(ids, judgement='On Track'):
    return {'academic_year': YEAR, 'half_term': 'autumn_1',
            **{f'judgement_{pid}_{key}': judgement for pid in ids['pupils'] for key, _label in FOUNDATION_SUBJECTS}}


def test_music_french_and_computing_are_foundation_subjects():
    keys = [key for key, _label in FOUNDATION_SUBJECTS]
    assert keys[-3:] == ['music', 'french', 'computing']
    assert dict(FOUNDATION_SUBJECTS)['french'] == 'French'


def test_new_subjects_have_a_box_for_every_pupil(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    page = _page(client)
    for subject in ('music', 'french', 'computing'):
        for pupil_id in ids['pupils']:
            _select(page, pupil_id, subject)
    for label in ('Music', 'French', 'Computing'):
        assert f'>{label}<' in page or f'{label}</th>' in page


def test_unsaved_boxes_start_at_on_track_and_are_marked_as_not_counted(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    page = _page(client)
    for pupil_id in ids['pupils']:
        for subject, _label in FOUNDATION_SUBJECTS:
            tag, _ = _select(page, pupil_id, subject)
            assert _selected(page, pupil_id, subject) == FOUNDATION_DEFAULT_JUDGEMENT == 'On Track'
            assert 'is-default-value' in tag
    assert "not counted until you press that subject's Save button" in page
    assert 'Quick save' not in page


def test_looking_at_the_page_saves_nothing_and_counts_nothing(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    page = _page(client)
    with app.app_context():
        assert FoundationResult.query.count() == 0
    total = len(ids['pupils']) * len(FOUNDATION_SUBJECTS)
    stats = re.findall(r'<div class="h5 mb-0 [^"]*">(\d+)</div>', page)[:4]
    assert stats == ['0', '0', '0', str(total)], 'Only Missing should be counted before anything is saved'


def test_saving_one_subject_saves_only_that_column(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    form = _form_for_everyone(ids)  # every box on the page says On Track
    form[f'judgement_{ids["pupils"][1]}_french'] = 'Working Towards'
    form['save_subject'] = 'french'
    assert client.post(URL, data=form).status_code == 302
    with app.app_context():
        rows = FoundationResult.query.all()
        assert {row.subject for row in rows} == {'french'}, 'other subjects must not be saved'
        assert len(rows) == len(ids['pupils'])
        saved = FoundationResult.query.filter_by(pupil_id=ids['pupils'][1], subject='french', half_term='autumn_1').one()
        assert saved.judgement == 'Working Towards'
    page = _page(client)
    assert _selected(page, ids['pupils'][1], 'french') == 'Working Towards'
    assert 'is-default-value' not in _select(page, ids['pupils'][1], 'french')[0]
    assert 'is-default-value' in _select(page, ids['pupils'][1], 'music')[0]
    stats = re.findall(r'<div class="h5 mb-0 [^"]*">(\d+)</div>', page)[:4]
    total = len(ids['pupils']) * len(FOUNDATION_SUBJECTS)
    assert stats == ['1', str(len(ids['pupils']) - 1), '0', str(total - len(ids['pupils']))]


def test_each_subject_can_be_saved_separately_in_turn(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    for subject in ('music', 'computing'):
        client.post(URL, data={**_form_for_everyone(ids), 'save_subject': subject})
    with app.app_context():
        assert {row.subject for row in FoundationResult.query.all()} == {'music', 'computing'}
        assert FoundationResult.query.count() == 2 * len(ids['pupils'])


def test_saving_without_choosing_a_subject_saves_nothing(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    client.post(URL, data=_form_for_everyone(ids))
    client.post(URL, data={**_form_for_everyone(ids), 'save_subject': 'maths'})
    with app.app_context():
        assert FoundationResult.query.count() == 0


def test_page_has_a_save_button_for_every_subject(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    page = _page(client)
    for key, _label in FOUNDATION_SUBJECTS:
        assert f'name="save_subject" value="{key}"' in page


def test_not_assessed_is_still_available_and_saves_nothing(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    form = _form_for_everyone(ids)
    form[f'judgement_{ids["pupils"][0]}_music'] = ''
    client.post(URL, data={**form, 'save_subject': 'music'})
    with app.app_context():
        assert FoundationResult.query.filter_by(pupil_id=ids['pupils'][0], subject='music').count() == 0
        assert FoundationResult.query.filter_by(pupil_id=ids['pupils'][1], subject='music').count() == 1
    # Not assessed is a real choice, but a box with nothing saved starts at On Track again (grey, uncounted).
    tag, options = _select(_page(client), ids['pupils'][0], 'music')
    assert '>Not assessed<' in options
    assert 'is-default-value' in tag


def test_previous_half_term_is_shown_as_a_hint_but_not_used_as_the_starting_value(world):  # noqa: F811
    app, ids = world
    with app.app_context():
        db.session.add(FoundationResult(pupil_id=ids['pupils'][0], school_id=ids['a'], academic_year=YEAR,
                                        half_term='autumn_1', subject='art', judgement='Working Towards'))
        db.session.commit()
    client = app.test_client(); login(client, ids['teacher'])
    page = _page(client, 'autumn_2')
    assert _selected(page, ids['pupils'][0], 'art') == 'On Track'
    assert 'Last: Working Towards' in page


def test_a_teacher_cannot_save_for_another_schools_pupil(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    form = _form_for_everyone(ids)
    form[f'judgement_{ids["other_pupil"]}_music'] = 'Exceeding'
    client.post(URL, data={**form, 'save_subject': 'music'})
    with app.app_context():
        assert FoundationResult.query.filter_by(pupil_id=ids['other_pupil']).count() == 0
