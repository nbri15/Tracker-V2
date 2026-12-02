"""Teachers can change the pass percentage as well as the maximum marks. Fictional, disposable data only."""
from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models import AssessmentConfiguration, AssessmentReview, AuditLog, Pupil, SubjectResult
from app.services.assessment_reliability import apply_result
from app.services.assessments import get_setting_defaults, get_subject_setting

from test_assessment_reliability import login, world  # noqa: F401  (world is a shared fixture)

SETUP = {'academic_year': '2026/27', 'subject': 'maths', 'term': 'autumn'}
CURRENT = {'paper_1_max': '40', 'paper_2_max': '35'}  # the defaults, so only the percentages differ


def _saved(app, ids):
    with app.app_context():
        return AssessmentConfiguration.query.filter_by(
            school_id=ids['a'], year_group=5, subject='maths', term='autumn', academic_year='2026/27').first()


def _defaults(app, ids):
    with app.app_context():
        setting = get_subject_setting(5, 'maths', 'autumn', '2026/27', school_id=ids['a'])
        return setting.below_are_threshold_percent, setting.exceeding_threshold_percent


def test_page_shows_pass_and_greater_depth_boxes(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    page = client.get('/teacher/assessments/setup', query_string=SETUP).get_data(as_text=True)
    assert 'name="below_are_threshold_percent"' in page and 'name="exceeding_threshold_percent"' in page


def test_teacher_changes_pass_percentage_after_a_preview(world):  # noqa: F811
    app, ids = world
    old_pass, old_gds = _defaults(app, ids)
    new_pass = min(old_pass + 5, old_gds)
    assert new_pass != old_pass
    client = app.test_client(); login(client, ids['teacher'])
    response = client.post('/teacher/assessments/setup', data={
        **SETUP, **CURRENT, 'below_are_threshold_percent': str(new_pass), 'exceeding_threshold_percent': str(old_gds)})
    assert response.status_code == 302 and '/assessments/review/' in response.location
    assert _saved(app, ids) is None, 'Nothing is saved until the preview is confirmed'
    client.post(response.location, data={'action': 'apply'}, follow_redirects=True)
    with app.app_context():
        saved = _saved(app, ids)
        assert saved.below_are_threshold_percent == new_pass
        assert saved.on_track_threshold_percent == new_pass, 'One Expected Standard boundary'
        assert saved.exceeding_threshold_percent == old_gds
        assert saved.paper_1_max == 40 and saved.paper_2_max == 35
        assert AuditLog.query.filter_by(action='assessment_threshold_changed', school_id=ids['a']).count() == 1
        assert AuditLog.query.filter_by(action='assessment_threshold_changed', user_id=ids['teacher']).count() == 1


def test_teacher_can_change_greater_depth_and_maximum_in_one_go(world):  # noqa: F811
    app, ids = world
    old_pass, old_gds = _defaults(app, ids)
    client = app.test_client(); login(client, ids['teacher'])
    response = client.post('/teacher/assessments/setup', data={
        **SETUP, 'paper_1_max': '50', 'paper_2_max': '35',
        'below_are_threshold_percent': str(old_pass), 'exceeding_threshold_percent': str(min(old_gds + 2, 100))})
    client.post(response.location, data={'action': 'apply'}, follow_redirects=True)
    with app.app_context():
        saved = _saved(app, ids)
        assert saved.paper_1_max == 50 and saved.combined_max == 85
        assert saved.below_are_threshold_percent == old_pass
        assert saved.exceeding_threshold_percent == min(old_gds + 2, 100)


def test_old_style_post_without_percentages_keeps_current_percentages(world):  # noqa: F811
    app, ids = world
    old_pass, old_gds = _defaults(app, ids)
    client = app.test_client(); login(client, ids['teacher'])
    response = client.post('/teacher/assessments/setup', data={**SETUP, 'paper_1_max': '50', 'paper_2_max': '35'})
    client.post(response.location, data={'action': 'apply'}, follow_redirects=True)
    with app.app_context():
        saved = _saved(app, ids)
        assert saved.below_are_threshold_percent == old_pass and saved.exceeding_threshold_percent == old_gds
        assert AuditLog.query.filter_by(action='assessment_threshold_changed').count() == 0


@pytest.mark.parametrize('bad', [
    {'below_are_threshold_percent': '101'},
    {'below_are_threshold_percent': '-1'},
    {'below_are_threshold_percent': 'abc'},
    {'below_are_threshold_percent': 'nan'},
    {'below_are_threshold_percent': 'inf'},
    {'below_are_threshold_percent': '90', 'exceeding_threshold_percent': '60'},  # pass above Greater Depth
    {'exceeding_threshold_percent': '101'},
])
def test_invalid_percentages_are_rejected_and_nothing_is_staged(world, bad):  # noqa: F811
    app, ids = world
    old_pass, old_gds = _defaults(app, ids)
    data = {**SETUP, **CURRENT, 'below_are_threshold_percent': str(old_pass), 'exceeding_threshold_percent': str(old_gds), **bad}
    client = app.test_client(); login(client, ids['teacher'])
    assert client.post('/teacher/assessments/setup', data=data).status_code == 200
    with app.app_context():
        assert AssessmentReview.query.count() == 0
    assert _saved(app, ids) is None


def test_nothing_changed_is_rejected(world):  # noqa: F811
    app, ids = world
    old_pass, old_gds = _defaults(app, ids)
    client = app.test_client(); login(client, ids['teacher'])
    response = client.post('/teacher/assessments/setup', data={
        **SETUP, **CURRENT, 'below_are_threshold_percent': str(old_pass), 'exceeding_threshold_percent': str(old_gds)})
    assert response.status_code == 200
    with app.app_context():
        assert AssessmentReview.query.count() == 0


def test_changing_the_pass_percentage_recalculates_the_band_for_the_whole_year_group(world):  # noqa: F811
    app, ids = world
    with app.app_context():
        pupil = db.session.get(Pupil, ids['pupils'][0])
        row = SubjectResult(pupil=pupil, pupil_id=pupil.id, school_id=ids['a'], academic_year='2026/27', term='autumn', subject='maths')
        apply_result(row, SimpleNamespace(school_id=ids['a'], **get_setting_defaults('maths')), 30, 10, cohort=5, assessment_year_group=5)
        db.session.commit()
        row_id, before = row.id, row.band_label
    assert before != 'Working Towards', 'Test set-up: 30 + 10 should start above Working Towards'
    _, old_gds = _defaults(app, ids)
    client = app.test_client(); login(client, ids['teacher'])
    response = client.post('/teacher/assessments/setup', data={
        **SETUP, **CURRENT, 'below_are_threshold_percent': str(old_gds), 'exceeding_threshold_percent': str(old_gds)})
    client.post(response.location, data={'action': 'apply'}, follow_redirects=True)
    with app.app_context():
        after = db.session.get(SubjectResult, row_id).band_label
        assert before != after and after == 'Working Towards'


def test_teacher_percentage_change_does_not_touch_another_school(world):  # noqa: F811
    app, ids = world
    old_pass, old_gds = _defaults(app, ids)
    client = app.test_client(); login(client, ids['teacher'])
    response = client.post('/teacher/assessments/setup', data={
        **SETUP, **CURRENT, 'school_id': ids['b'],
        'below_are_threshold_percent': str(min(old_pass + 5, old_gds)), 'exceeding_threshold_percent': str(old_gds)})
    client.post(response.location, data={'action': 'apply'}, follow_redirects=True)
    with app.app_context():
        assert AssessmentConfiguration.query.filter_by(school_id=ids['b']).count() == 0
        assert AssessmentConfiguration.query.filter_by(school_id=ids['a']).count() == 1


def test_percentage_form_is_for_teachers_only(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['admin'])
    assert client.post('/teacher/assessments/setup', data={**SETUP, **CURRENT, 'below_are_threshold_percent': '60'}).status_code == 403
