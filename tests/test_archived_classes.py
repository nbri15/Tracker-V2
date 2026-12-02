"""Restore and delete buttons on the archived classes list. Fictional, disposable data only."""
from app.extensions import db
from app.models import AuditLog, SchoolClass

from test_assessment_reliability import login, world  # noqa: F401  (world is a shared fixture)


def _archived_class(app, school_id, name='Old Willow', year_group=3):
    with app.app_context():
        school_class = SchoolClass(name=name, year_group=year_group, school_id=school_id, is_active=False)
        db.session.add(school_class)
        db.session.commit()
        return school_class.id


def _post(client, action, class_id, show_archived=True):
    data = {'action': action, 'class_id': class_id}
    if show_archived:
        data['show_archived'] = '1'
    return client.post('/admin/classes', data=data)


def test_archived_list_shows_restore_and_delete_buttons(world):  # noqa: F811
    app, ids = world
    class_id = _archived_class(app, ids['a'])
    client = app.test_client()
    login(client, ids['admin'])
    page = client.get('/admin/classes?show_archived=1').get_data(as_text=True)
    assert 'Old Willow' in page
    assert f'data-archived-class="{class_id}"' in page
    assert 'value="restore_class"' in page and 'value="delete_class"' in page


def test_delete_empty_archived_class_removes_it_and_is_logged(world):  # noqa: F811
    app, ids = world
    class_id = _archived_class(app, ids['a'])
    client = app.test_client()
    login(client, ids['admin'])
    response = _post(client, 'delete_class', class_id)
    assert response.status_code == 302
    assert 'show_archived=1' in response.headers['Location']
    with app.app_context():
        assert db.session.get(SchoolClass, class_id) is None
        entry = AuditLog.query.filter_by(action='class_deleted', target_id=class_id).one()
        assert entry.school_id == ids['a'] and entry.user_id == ids['admin']


def test_delete_archived_class_with_pupils_is_blocked(world):  # noqa: F811
    app, ids = world
    with app.app_context():
        school_class = db.session.get(SchoolClass, ids['ca'])  # Oak has two fictional pupils
        school_class.is_active = False
        db.session.commit()
    client = app.test_client()
    login(client, ids['admin'])
    _post(client, 'delete_class', ids['ca'])
    with app.app_context():
        assert db.session.get(SchoolClass, ids['ca']) is not None
        assert AuditLog.query.filter_by(action='class_deleted').count() == 0


def test_restore_archived_class_makes_it_active_and_is_logged(world):  # noqa: F811
    app, ids = world
    class_id = _archived_class(app, ids['a'])
    client = app.test_client()
    login(client, ids['admin'])
    assert _post(client, 'restore_class', class_id).status_code == 302
    with app.app_context():
        assert db.session.get(SchoolClass, class_id).is_active is True
        assert AuditLog.query.filter_by(action='class_restored', target_id=class_id).count() == 1


def test_school_a_admin_cannot_restore_or_delete_school_b_class(world):  # noqa: F811
    app, ids = world
    foreign_id = _archived_class(app, ids['b'], name='Other Oak')
    client = app.test_client()
    login(client, ids['admin'])  # admin of School A
    assert _post(client, 'delete_class', foreign_id).status_code == 404
    assert _post(client, 'restore_class', foreign_id).status_code == 404
    with app.app_context():
        school_class = db.session.get(SchoolClass, foreign_id)
        assert school_class is not None and school_class.is_active is False
        assert AuditLog.query.count() == 0


def test_school_a_archived_list_does_not_show_school_b_classes(world):  # noqa: F811
    app, ids = world
    _archived_class(app, ids['b'], name='Other Oak')
    client = app.test_client()
    login(client, ids['admin'])
    assert 'Other Oak' not in client.get('/admin/classes?show_archived=1').get_data(as_text=True)


def test_teacher_cannot_delete_or_restore_classes(world):  # noqa: F811
    app, ids = world
    class_id = _archived_class(app, ids['a'])
    client = app.test_client()
    login(client, ids['teacher'])
    assert _post(client, 'delete_class', class_id).status_code == 403
    assert _post(client, 'restore_class', class_id).status_code == 403
    with app.app_context():
        assert db.session.get(SchoolClass, class_id) is not None
