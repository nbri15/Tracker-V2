"""A blank later-term row must not hide an earlier term's real result. Fictional data only."""
from app.extensions import db
from app.models import SubjectResult
from test_assessment_reliability import login, world  # noqa: F401


def _autumn_result_plus_blank_summer_row(app, ids):
    with app.app_context():
        pupil_id = ids['pupils'][0]
        db.session.add(SubjectResult(pupil_id=pupil_id, school_id=ids['a'], academic_year='2026/27', term='autumn',
                                     subject='maths', combined_score=50, combined_percent=66.7, band_label='On Track'))
        db.session.add(SubjectResult(pupil_id=pupil_id, school_id=ids['a'], academic_year='2026/27', term='summer',
                                     subject='maths', combined_score=0))
        db.session.commit()
    return pupil_id


def test_profile_default_view_uses_latest_real_result(world):  # noqa: F811
    app, ids = world
    pupil_id = _autumn_result_plus_blank_summer_row(app, ids)
    client = app.test_client(); login(client, ids['teacher'])
    html = client.get(f'/pupils/{pupil_id}').get_data(as_text=True)
    assert 'Missing Maths result' not in html
    assert '66.7%' in html


def test_pupil_list_shows_latest_real_band(world):  # noqa: F811
    app, ids = world
    pupil_id = _autumn_result_plus_blank_summer_row(app, ids)
    client = app.test_client(); login(client, ids['teacher'])
    html = client.get('/pupils').get_data(as_text=True)
    row = html[html.index(f'/pupils/{pupil_id}'):]
    row = row[:row.index('</tr>')]
    assert '>OT<' in row
