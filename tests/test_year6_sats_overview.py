"""Year 6 homepage / admin overview show SATs results when Year 6 is in SATs mode. Fictional data only."""
import re

from app.extensions import db
from app.models import Pupil, SatsResult, SchoolClass, TrackerModeSetting, User
from app.services.sats_overview import build_year6_sats_summary, scaled_colour

from test_assessment_reliability import login, world  # noqa: F401

YEAR = '2026/27'


def _y6(app, ids, mode='sats'):
    """A Year 6 class + teacher in each school, with fake pupils and scores. Returns ids."""
    with app.app_context():
        out = {}
        for key, school_id in (('a', ids['a']), ('b', ids['b'])):
            teacher = User(username=f'y6-teacher-{key}', role='teacher', school_id=school_id, is_active=True)
            teacher.set_password('password123')
            klass = SchoolClass(name=f'Elm {key.upper()}', year_group=6, school_id=school_id, teacher=teacher, is_active=True)
            db.session.add_all([teacher, klass]); db.session.flush()
            db.session.add(TrackerModeSetting(year_group=6, tracker_mode=mode, school_id=school_id))
            pupils = [Pupil(first_name=n, last_name=f'Synth{key.upper()}', gender='Female', class_id=klass.id, school_id=school_id, is_active=True)
                      for n in ('Alice', 'Beth', 'Cara')]
            db.session.add_all(pupils); db.session.flush()
            out[key] = dict(teacher=teacher.id, klass=klass.id, pupils=[p.id for p in pupils])
        # School A: Alice has exam 1 (95/105/118) then exam 2 (112, nothing else); Beth only exam 1 (100); Cara nothing.
        a = out['a']['pupils']
        rows = [(a[0], 1, 95, 105, 118), (a[0], 2, 112, None, None), (a[1], 1, 100, None, None)]
        # School B has a score that must never show in School A.
        rows.append((out['b']['pupils'][0], 1, 77, 77, 77))
        for pid, exam, m, r, s in rows:
            school_id = ids['a'] if pid in a else ids['b']
            db.session.add(SatsResult(school_id=school_id, pupil_id=pid, subject='maths', assessment_point=exam, academic_year=YEAR,
                                      exam_number=exam, maths_scaled_score=m, reading_scaled_score=r, spag_scaled_score=s))
        db.session.commit()
        return out


def test_colour_bands():
    assert [scaled_colour(s) for s in (None, 80, 99, 100, 109, 110, 120)] == ['', 'low', 'low', 'mid', 'mid', 'high', 'high']


def test_summary_uses_each_pupils_latest_score_per_subject(world):  # noqa: F811
    app, ids = world
    y6 = _y6(app, ids)
    with app.app_context():
        klass = db.session.get(SchoolClass, y6['a']['klass'])
        summary = build_year6_sats_summary(ids['a'], YEAR, [klass], include_pupils=True)
    maths, reading, spag = summary['subjects']
    assert (maths['low'], maths['mid'], maths['high'], maths['entered'], maths['missing']) == (0, 1, 1, 2, 1)  # Alice 112, Beth 100
    assert (reading['mid'], reading['entered']) == (1, 1) and reading['average'] == 105  # Alice's exam-1 reading still counts
    assert (spag['high'], spag['entered']) == (1, 1)
    assert summary['pupil_total'] == 3 and summary['latest_exam'] == 2
    assert 77 not in [row['scores'][k] for row in summary['pupils'] for k in row['scores']]


def test_teacher_homepage_shows_sats_not_the_usual_tracker(world):  # noqa: F811
    app, ids = world
    y6 = _y6(app, ids)
    client = app.test_client(); login(client, y6['a']['teacher'])
    page = client.get('/dashboard/teacher', query_string={'academic_year': YEAR}).get_data(as_text=True)
    assert 'Year 6 SATs results' in page and 'Open SATs tracker' in page
    assert 'Most recent subject summary' not in page and 'Show subject charts' not in page
    assert 'Alice SynthA' in page and '>112<' in page
    assert 'SynthB' not in page and '>77<' not in page


def test_teacher_homepage_unchanged_when_year6_uses_the_usual_tracker(world):  # noqa: F811
    app, ids = world
    y6 = _y6(app, ids, mode='normal')
    client = app.test_client(); login(client, y6['a']['teacher'])
    page = client.get('/dashboard/teacher', query_string={'academic_year': YEAR}).get_data(as_text=True)
    assert 'Most recent subject summary' in page and 'Year 6 SATs results' not in page


def test_other_year_groups_keep_the_usual_homepage(world):  # noqa: F811
    app, ids = world
    _y6(app, ids)
    client = app.test_client(); login(client, ids['teacher'])  # Year 5 teacher
    page = client.get('/dashboard/teacher', query_string={'academic_year': YEAR}).get_data(as_text=True)
    assert 'Most recent subject summary' in page and 'Year 6 SATs results' not in page


def test_admin_overview_shows_sats_for_year6_only_for_own_school(world):  # noqa: F811
    app, ids = world
    y6 = _y6(app, ids)
    client = app.test_client(); login(client, ids['admin'])
    page = client.get('/dashboard/admin', query_string={'academic_year': YEAR}).get_data(as_text=True)
    assert 'Year 6 SATs results' in page and 'Elm A' in page
    assert 'Elm B' not in page
    by_class = page.split('By class', 1)[1]
    assert 'Elm A' not in by_class  # Year 6 is in the SATs panel, not the usual table
    assert 'Oak' in by_class        # other year groups stay in the usual table


def test_admin_overview_unchanged_when_year6_uses_the_usual_tracker(world):  # noqa: F811
    app, ids = world
    _y6(app, ids, mode='normal')
    client = app.test_client(); login(client, ids['admin'])
    page = client.get('/dashboard/admin', query_string={'academic_year': YEAR}).get_data(as_text=True)
    assert 'Year 6 SATs results' not in page
    assert 'Elm A' in page.split('By class', 1)[1]
