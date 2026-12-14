"""Service helpers for KS1 phonics tracker."""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import PhonicsScore, PhonicsTestColumn, Pupil
from app.utils import log_audit_event

KS1_YEAR_GROUPS = {1, 2}
DEFAULT_PHONICS_COLUMNS = ('Test 1', 'Test 2', 'Test 3', 'Test 4')


class PhonicsValidationError(ValueError):
    """Raised when phonics tracker input is invalid."""


def is_ks1_year_group(year_group: int | None) -> bool:
    return year_group in KS1_YEAR_GROUPS


def _phonics_columns_query(year_group: int, school_id: int):
    return (
        PhonicsTestColumn.query
        .filter_by(school_id=school_id, year_group=year_group)
        .order_by(PhonicsTestColumn.display_order, PhonicsTestColumn.id)
    )


def ensure_phonics_columns(year_group: int, school_id: int, *, include_hidden: bool = False) -> list[PhonicsTestColumn]:
    """Return this school's phonics tests for a year group, creating Test 1-4 the first time.

    Hidden tests (is_active False) are left out unless include_hidden is True. Default tests are only
    created when the year group has no tests at all, so hiding every test can never re-create clashing
    defaults. New defaults are committed straight away: if they were only flushed, a page view would
    roll them back and PostgreSQL would hand out different ids on the next request, so the first save
    would silently miss every score typed in.
    """

    columns = _phonics_columns_query(year_group, school_id).all()
    if not columns:
        for display_order, name in enumerate(DEFAULT_PHONICS_COLUMNS, start=1):
            db.session.add(
                PhonicsTestColumn(
                    year_group=year_group,
                    school_id=school_id,
                    name=name,
                    display_order=display_order,
                    is_active=True,
                )
            )
        try:
            db.session.commit()
        except IntegrityError:
            # Another teacher opened the page at the same moment and created them first.
            db.session.rollback()
        columns = _phonics_columns_query(year_group, school_id).all()
    return columns if include_hidden else [column for column in columns if column.is_active]


def _parse_score(raw_value: str, pupil: Pupil, column: PhonicsTestColumn) -> int | None:
    value = (raw_value or '').strip()
    if value == '':
        return None
    try:
        parsed = int(value)
    except ValueError as exc:
        raise PhonicsValidationError(f'{pupil.full_name} · {column.name}: score must be a whole number.') from exc
    if parsed < 0:
        raise PhonicsValidationError(f'{pupil.full_name} · {column.name}: score cannot be negative.')
    return parsed


def _check_unique_names(columns: list[PhonicsTestColumn]) -> None:
    seen: dict[str, str] = {}
    for column in columns:
        key = column.name.strip().casefold()
        if key in seen:
            raise PhonicsValidationError(f'Two tests are called "{column.name}". Give each test a different name.')
        seen[key] = column.name


def save_phonics_columns(year_group: int, school_id: int, form_data) -> list[PhonicsTestColumn]:
    """Save names, order and Use ticks. Only tests that were on the submitted form are changed."""

    columns = ensure_phonics_columns(year_group, school_id, include_hidden=True)
    for index, column in enumerate(columns, start=1):
        if f'column_name_{column.id}' not in form_data:
            continue  # added by someone else after this page was opened: leave it alone
        name = (form_data.get(f'column_name_{column.id}', '') or '').strip()[:120]
        column.name = name or f'Test {index}'
        display_raw = (form_data.get(f'display_order_{column.id}', '') or '').strip()
        try:
            column.display_order = int(display_raw or index)
        except ValueError as exc:
            raise PhonicsValidationError(f'{column.name}: order must be a whole number.') from exc
        column.is_active = form_data.get(f'is_active_{column.id}') == 'on'
        db.session.add(column)

    _check_unique_names(columns)
    if not any(column.is_active for column in columns):
        raise PhonicsValidationError('Keep at least one test in use. Untick only the tests you do not do.')

    return sorted(columns, key=lambda item: (item.display_order, item.id))


def add_phonics_column(year_group: int, school_id: int, form_data) -> PhonicsTestColumn:
    columns = ensure_phonics_columns(year_group, school_id, include_hidden=True)
    name = (form_data.get('new_column_name', '') or '').strip()[:120] or f'Test {len(columns) + 1}'
    for existing in columns:
        if existing.name.strip().casefold() == name.casefold():
            hint = '' if existing.is_active else ' It is not in use at the moment: tick Use next to it and save.'
            raise PhonicsValidationError(f'There is already a test called "{existing.name}".{hint}')
    display_raw = (form_data.get('new_column_order', '') or '').strip()
    try:
        display_order = int(display_raw or (max((c.display_order for c in columns), default=0) + 1))
    except ValueError as exc:
        raise PhonicsValidationError('New test order must be a whole number.') from exc

    column = PhonicsTestColumn(
        year_group=year_group,
        school_id=school_id,
        name=name,
        display_order=display_order,
        is_active=True,
    )
    db.session.add(column)
    db.session.flush()
    return column


def remove_phonics_column(year_group: int, school_id: int, column_id) -> tuple[str, PhonicsTestColumn]:
    """Delete a test with no scores, or hide it (keeping its scores) if it has any.

    Returns ('deleted' or 'hidden', column).
    """

    try:
        column_id = int(column_id)
    except (TypeError, ValueError) as exc:
        raise PhonicsValidationError('Choose a test to remove.') from exc
    columns = ensure_phonics_columns(year_group, school_id, include_hidden=True)
    column = next((item for item in columns if item.id == column_id), None)
    if column is None:
        raise PhonicsValidationError('That test could not be found. Refresh the page and try again.')

    others_in_use = [item for item in columns if item.id != column.id and item.is_active]
    if not others_in_use:
        raise PhonicsValidationError('Keep at least one test in use.')

    has_scores = (
        PhonicsScore.query
        .filter(PhonicsScore.phonics_test_column_id == column.id, PhonicsScore.score.isnot(None))
        .first()
        is not None
    )
    if has_scores:
        column.is_active = False
        db.session.add(column)
        return 'hidden', column
    db.session.delete(column)
    return 'deleted', column


def handle_phonics_post(form_data, *, year_group: int, school_id: int, pupils: list[Pupil], academic_year: str) -> str:
    """Carry out one phonics form action for the teacher or admin page. Returns the success message.

    The caller commits, or rolls back on PhonicsValidationError.
    """

    action = form_data.get('action', 'save_scores')
    if action == 'save_columns':
        save_phonics_columns(year_group, school_id, form_data)
        return 'Phonics tests updated.'
    if action == 'add_column':
        column = add_phonics_column(year_group, school_id, form_data)
        return f'Added phonics test {column.name}.'
    if action == 'remove_column':
        outcome, column = remove_phonics_column(year_group, school_id, form_data.get('column_id'))
        log_audit_event(f'phonics_test_{outcome}', 'phonics_test_column', column.id, school_id=school_id, details=column.name)
        if outcome == 'hidden':
            return f'{column.name} already has scores, so it has been hidden rather than deleted. The scores are kept; tick Use to bring it back.'
        return f'Removed {column.name}.'
    columns_in_use = ensure_phonics_columns(year_group, school_id)
    save_phonics_scores(pupils, columns_in_use, academic_year, school_id, form_data)
    return 'Phonics scores saved.'


def build_phonics_tracker_rows(pupils: list[Pupil], columns: list[PhonicsTestColumn], academic_year: str, school_id: int) -> list[dict]:
    column_ids = [column.id for column in columns]
    score_rows = (
        PhonicsScore.query
        .filter(
            PhonicsScore.academic_year == academic_year,
            PhonicsScore.school_id == school_id,
            PhonicsScore.pupil_id.in_([pupil.id for pupil in pupils]) if pupils else False,
            PhonicsScore.phonics_test_column_id.in_(column_ids) if column_ids else False,
        )
        .all()
    ) if pupils and columns else []
    score_lookup = {(row.pupil_id, row.phonics_test_column_id): row for row in score_rows}

    rows: list[dict] = []
    for pupil in pupils:
        values: dict[int, int | None] = {}
        latest_score = None
        for column in columns:
            record = score_lookup.get((pupil.id, column.id))
            value = record.score if record else None
            values[column.id] = value
            if column.is_active and value is not None:
                latest_score = value
        flags = []
        if pupil.pupil_premium:
            flags.append('PP')
        if pupil.laps:
            flags.append('LAPS')
        if pupil.service_child:
            flags.append('Service')
        rows.append({'pupil': pupil, 'scores': values, 'latest_score': latest_score, 'flags': ' · '.join(flags) if flags else '—'})
    return rows


def save_phonics_scores(pupils: list[Pupil], columns: list[PhonicsTestColumn], academic_year: str, school_id: int, form_data) -> None:
    pupil_ids = [pupil.id for pupil in pupils]
    column_ids = [column.id for column in columns]
    existing_rows = (
        PhonicsScore.query
        .filter(
            PhonicsScore.academic_year == academic_year,
            PhonicsScore.school_id == school_id,
            PhonicsScore.pupil_id.in_(pupil_ids) if pupil_ids else False,
            PhonicsScore.phonics_test_column_id.in_(column_ids) if column_ids else False,
        )
        .all()
    ) if pupils and columns else []
    existing_lookup = {(row.pupil_id, row.phonics_test_column_id): row for row in existing_rows}

    for pupil in pupils:
        for column in columns:
            field = f'score_{pupil.id}_{column.id}'
            if field not in form_data:
                continue  # not on the page that was submitted: never blank a score the teacher could not see
            score = _parse_score(form_data.get(field, ''), pupil, column)
            existing = existing_lookup.get((pupil.id, column.id))
            if score is None:
                if existing:
                    db.session.delete(existing)
                continue
            record = existing or PhonicsScore(
                pupil_id=pupil.id,
                school_id=school_id,
                academic_year=academic_year,
                phonics_test_column_id=column.id,
            )
            record.score = score
            db.session.add(record)


def sort_phonics_tracker_rows(rows: list[dict], sort_column: str, sort_direction: str) -> list[dict]:
    reverse = sort_direction == 'desc'
    if sort_column == 'name':
        return sorted(
            rows,
            key=lambda row: (
                row['pupil'].last_name.lower(),
                row['pupil'].first_name.lower(),
                row['pupil'].id,
            ),
            reverse=reverse,
        )
    if sort_column.startswith('column_'):
        try:
            column_id = int(sort_column.split('_', 1)[1])
        except (TypeError, ValueError):
            return sorted(
                rows,
                key=lambda row: (
                    row['pupil'].last_name.lower(),
                    row['pupil'].first_name.lower(),
                    row['pupil'].id,
                ),
            )
        populated = [row for row in rows if row['scores'].get(column_id) is not None]
        empty = sorted(
            [row for row in rows if row['scores'].get(column_id) is None],
            key=lambda row: (
                row['pupil'].last_name.lower(),
                row['pupil'].first_name.lower(),
                row['pupil'].id,
            ),
        )
        populated = sorted(
            populated,
            key=lambda row: (
                row['scores'].get(column_id),
                row['pupil'].last_name.lower(),
                row['pupil'].first_name.lower(),
                row['pupil'].id,
            ),
            reverse=reverse,
        )
        return (populated + empty) if reverse else (empty + populated)
    return sorted(
        rows,
        key=lambda row: (
            row['pupil'].last_name.lower(),
            row['pupil'].first_name.lower(),
            row['pupil'].id,
        ),
    )
