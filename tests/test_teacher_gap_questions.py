"""Teachers can add GAP questions to their own class's template. Fictional data only."""
from app.extensions import db
from app.models import AuditLog, GapQuestion, GapScore, GapTemplate

from test_assessment_reliability import login, world  # noqa: F401

YEAR = '2026/27'
URL = '/teacher/maths/gap'
QS = {'academic_year': YEAR, 'term': 'autumn'}


def _add(client, label='1', max_='2', topic='Fractions', paper='paper_1', **extra):
    return client.post(URL, query_string=QS, data={'action': 'add_question', 'active_paper': paper,
                       'new_label': label, 'new_max': max_, 'new_topic': topic, **extra})


def _questions(app, school_id):
    with app.app_context():
        return [(q.paper_key, q.question_label, q.max_score, q.question_type, q.display_order)
                for q in GapQuestion.query.filter_by(school_id=school_id).order_by(GapQuestion.display_order)]


def test_page_shows_the_add_question_form(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    page = client.get(URL, query_string=QS).get_data(as_text=True)
    assert 'name="new_label"' in page and 'Add question' in page
    assert 'managed by your school administrator' not in page


def test_teacher_can_add_questions_in_order_to_either_paper(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    assert _add(client, '1', '2').status_code == 302
    assert _add(client, '2a', '3', '').status_code == 302
    assert _add(client, '1', '4', 'Shape', paper='paper_2').status_code == 302
    assert _questions(app, ids['a']) == [
        ('paper_1', '1', 2, 'Fractions', 0), ('paper_1', '2a', 3, None, 1), ('paper_2', '1', 4, 'Shape', 2)]
    page = client.get(URL, query_string=QS).get_data(as_text=True)
    assert 'value="2a"' in page


def test_added_question_takes_marks_and_existing_marks_are_kept(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    _add(client, '1', '2')
    with app.app_context():
        first = GapQuestion.query.one().id
    client.post(URL, query_string=QS, data={'action': 'save_gap', 'active_paper': 'paper_1',
                'question_id[]': [str(first)], 'question_paper[]': ['paper_1'], 'question_label[]': ['1'],
                'question_type[]': ['Fractions'], 'question_max[]': ['2'], f'score_{ids["pupils"][0]}_{first}': '2'})
    _add(client, '2', '1')
    with app.app_context():
        assert GapQuestion.query.count() == 2
        assert GapScore.query.filter_by(question_id=first, pupil_id=ids['pupils'][0]).one().score == 2


def test_bad_input_is_refused_and_nothing_is_added(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    _add(client, '1', '2')
    for kwargs in (dict(label=''), dict(label='x' * 21), dict(max_='abc'), dict(max_='-1'), dict(max_='101'),
                   dict(label='1'), dict(paper='paper_9'), dict(topic='t' * 121)):
        _add(client, **kwargs)
    assert len(_questions(app, ids['a'])) == 1


def test_adding_is_audited(world):  # noqa: F811
    app, ids = world
    client = app.test_client(); login(client, ids['teacher'])
    _add(client, '5', '3')
    with app.app_context():
        assert AuditLog.query.filter_by(action='gap_question_added', school_id=ids['a']).count() == 1


def test_school_b_never_sees_or_changes_school_a_questions(world):  # noqa: F811
    app, ids = world
    a = app.test_client(); login(a, ids['teacher'])
    _add(a, '1', '2', 'Secret A topic')
    b = app.test_client(); login(b, ids['other'])
    page = b.get(URL, query_string=QS).get_data(as_text=True)
    assert 'Secret A topic' not in page
    _add(b, '9', '5')
    assert [q[1] for q in _questions(app, ids['a'])] == ['1']
    assert [q[1] for q in _questions(app, ids['b'])] == ['9']
    with app.app_context():
        assert GapTemplate.query.filter_by(school_id=ids['b']).count() == 1
