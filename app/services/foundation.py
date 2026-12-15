"""Service helpers for the Foundation tracker."""

from __future__ import annotations

from collections import Counter

from app.extensions import db
from app.models import FoundationResult, FoundationSubjectPlan, Pupil
from app.services.assessments import get_class_pupil_query, get_latest_previous_assessment
from app.utils import log_audit_event

FOUNDATION_SUBJECTS = (
    ('re', 'RE'),
    ('science', 'Science'),
    ('history', 'History'),
    ('geography', 'Geography'),
    ('dt', 'DT'),
    ('art', 'Art'),
    ('pe', 'PE 1'),
    ('pe_2', 'PE 2'),
    ('music', 'Music'),
    ('french', 'French'),
    ('computing', 'Computing'),
)
FOUNDATION_HALF_TERMS = (
    ('autumn_1', 'Autumn 1'),
    ('autumn_2', 'Autumn 2'),
    ('spring_1', 'Spring 1'),
    ('spring_2', 'Spring 2'),
    ('summer_1', 'Summer 1'),
    ('summer_2', 'Summer 2'),
)
FOUNDATION_JUDGEMENTS = (
    ('', 'Not assessed'),
    ('Working Towards', 'Working Towards'),
    ('On Track', 'On Track'),
    ('Exceeding', 'Exceeding'),
)
JUDGED = ('Working Towards', 'On Track', 'Exceeding')
# Every box on the teacher page starts here so teachers only change the exceptions.
# It is only a starting position: nothing counts until the teacher presses save.
FOUNDATION_DEFAULT_JUDGEMENT = 'On Track'
FOUNDATION_JUDGEMENT_THEMES = {
    'Working Towards': 'band-wts',
    'On Track': 'band-ot',
    'Exceeding': 'band-gds',
}

# Subjects left unticked in the menu until a teacher ticks them. Languages are a KS2 subject, so
# Reception, Year 1 and Year 2 start without French.
FOUNDATION_KS1_SKIPPED = frozenset({'french'})


class FoundationValidationError(ValueError):
    """Raised when foundation tracker input is invalid."""


def _in_subject_order(keys) -> list[str]:
    wanted = set(keys)
    return [key for key, _label in FOUNDATION_SUBJECTS if key in wanted]


def default_foundation_subjects(year_group: int | None) -> list[str]:
    keys = [key for key, _label in FOUNDATION_SUBJECTS]
    if year_group is not None and year_group <= 2:
        keys = [key for key in keys if key not in FOUNDATION_KS1_SKIPPED]
    return keys


def get_foundation_subject_plan(school_class, academic_year: str, half_term: str, pupil_ids: list[int] | None = None) -> dict:
    """Which subjects this class shows for one half term.

    Returns ``subject_keys`` (in the usual order), ``saved`` (True once a teacher has saved the menu for this
    half term) and ``copied_from`` (the half term label the suggestion came from, if any). Before the menu is
    saved the suggestion is the last saved half term this year, otherwise every subject (minus French for
    Reception to Year 2). Subjects that already have judgements this half term are always included so that
    nothing saved is hidden without the teacher seeing it.
    """

    plans = {
        plan.half_term: plan
        for plan in FoundationSubjectPlan.query.filter_by(
            school_id=school_class.school_id, class_id=school_class.id, academic_year=academic_year,
        ).all()
    }
    if half_term in plans:
        return {'subject_keys': _in_subject_order(plans[half_term].subject_keys), 'saved': True, 'copied_from': None}

    order = [key for key, _label in FOUNDATION_HALF_TERMS]
    earlier = [term for term in order[:order.index(half_term)] if term in plans] if half_term in order else []
    if earlier:
        keys, copied_from = set(plans[earlier[-1]].subject_keys), _half_term_label(earlier[-1])
    else:
        keys, copied_from = set(default_foundation_subjects(school_class.year_group)), None

    if pupil_ids:
        keys |= {
            row[0] for row in db.session.query(FoundationResult.subject).filter(
                FoundationResult.pupil_id.in_(pupil_ids),
                FoundationResult.academic_year == academic_year,
                FoundationResult.half_term == half_term,
                FoundationResult.judgement.isnot(None),
            ).distinct()
        }
    return {'subject_keys': _in_subject_order(keys), 'saved': False, 'copied_from': copied_from}


def save_foundation_subject_plan(school_class, academic_year: str, half_term: str, form_data, user_id: int | None = None) -> list[str]:
    """Save the ticked subjects for this class and half term.

    Judgements already saved this half term for subjects that are now unticked are cleared (notes are kept),
    because the class is not being assessed in them. Returns the labels of the subjects that were cleared.
    """

    known = {key for key, _label in FOUNDATION_SUBJECTS}
    ticked = _in_subject_order(key for key in form_data.getlist('subjects') if key in known)
    unticked = [key for key in known if key not in ticked]

    plan = FoundationSubjectPlan.query.filter_by(
        school_id=school_class.school_id, class_id=school_class.id, academic_year=academic_year, half_term=half_term,
    ).first()
    if plan is None:
        plan = FoundationSubjectPlan(
            school_id=school_class.school_id, class_id=school_class.id, academic_year=academic_year, half_term=half_term,
        )
    plan.subjects = ','.join(ticked)
    plan.updated_by_user_id = user_id
    db.session.add(plan)

    class_pupil_ids = [pupil.id for pupil in get_class_pupil_query(school_class, academic_year).all()]
    cleared = set()
    if class_pupil_ids and unticked:
        for record in FoundationResult.query.filter(
            FoundationResult.pupil_id.in_(class_pupil_ids),
            FoundationResult.academic_year == academic_year,
            FoundationResult.half_term == half_term,
            FoundationResult.subject.in_(unticked),
        ).all():
            if record.judgement:
                cleared.add(record.subject)
            if record.note:
                record.judgement = None
                db.session.add(record)
            else:
                db.session.delete(record)

    labels = dict(FOUNDATION_SUBJECTS)
    log_audit_event(
        'foundation_subjects_updated', 'class', school_class.id, school_id=school_class.school_id,
        details=f'{academic_year} {half_term}: {",".join(ticked) or "none"}',
    )
    return [labels[key] for key in _in_subject_order(cleared)]


def get_foundation_half_term(value: str | None) -> str:
    half_term = (value or FOUNDATION_HALF_TERMS[0][0]).strip().lower()
    valid_values = {item[0] for item in FOUNDATION_HALF_TERMS}
    return half_term if half_term in valid_values else FOUNDATION_HALF_TERMS[0][0]


def build_foundation_tracker_rows(pupils: list[Pupil], academic_year: str, half_term: str, subject_keys: list[str] | None = None) -> list[dict]:
    shown_subjects = [item for item in FOUNDATION_SUBJECTS if subject_keys is None or item[0] in subject_keys]
    pupil_ids = [pupil.id for pupil in pupils]
    rows = []
    results = []
    if pupil_ids:
        results = (
            FoundationResult.query.filter(
                FoundationResult.pupil_id.in_(pupil_ids),
                FoundationResult.academic_year == academic_year,
                FoundationResult.half_term == half_term,
            )
            .order_by(FoundationResult.subject)
            .all()
        )

    lookup = {(record.pupil_id, record.subject): record for record in results}
    for pupil in pupils:
        judgements = {}
        notes = {}
        saved = {}
        ghost_judgements = {}
        for subject_key, _subject_label in shown_subjects:
            record = lookup.get((pupil.id, subject_key))
            saved[subject_key] = record is not None
            judgements[subject_key] = (record.judgement or '') if record else ''
            notes[subject_key] = record.note if record else ''
            ghost_judgements[subject_key] = '' if record else (
                get_latest_previous_assessment(
                    pupil_id=pupil.id,
                    subject=subject_key,
                    current_term=half_term,
                    academic_year=academic_year,
                ) or ''
            )
        rows.append({'pupil': pupil, 'judgements': judgements, 'saved': saved, 'ghost_judgements': ghost_judgements, 'notes': notes})
    return rows


def build_foundation_summary(rows: list[dict], subject_keys: list[str] | None = None) -> dict:
    shown_subjects = [item for item in FOUNDATION_SUBJECTS if subject_keys is None or item[0] in subject_keys]
    judgement_counter = Counter({'Working Towards': 0, 'On Track': 0, 'Exceeding': 0, 'Missing': 0})
    subject_summary = {
        subject_key: Counter({'Working Towards': 0, 'On Track': 0, 'Exceeding': 0, 'Missing': 0})
        for subject_key, _label in shown_subjects
    }

    for row in rows:
        for subject_key, _subject_label in shown_subjects:
            judgement = row['judgements'].get(subject_key)
            key = judgement if judgement in {'Working Towards', 'On Track', 'Exceeding'} else 'Missing'
            judgement_counter[key] += 1
            subject_summary[subject_key][key] += 1

    return {'overall': judgement_counter, 'by_subject': subject_summary}


def save_foundation_results(
    pupils: list[Pupil], academic_year: str, half_term: str, form_data, user_id: int | None = None,
    subject_keys: list[str] | None = None,
) -> None:
    """Save the judgement boxes that were on the page.

    "Not assessed" is kept as a saved record with no judgement, so the box stays "Not assessed" next time
    instead of going back to the On Track starting value. Subjects that were not on the page are never
    touched.
    """

    pupil_ids = [pupil.id for pupil in pupils]
    if not pupil_ids:
        return

    subject_keys = [key for key, _label in FOUNDATION_SUBJECTS if subject_keys is None or key in subject_keys]
    if not subject_keys:
        return
    existing_rows = (
        FoundationResult.query.filter(
            FoundationResult.pupil_id.in_(pupil_ids),
            FoundationResult.academic_year == academic_year,
            FoundationResult.half_term == half_term,
            FoundationResult.subject.in_(subject_keys),
        ).all()
    )
    existing_lookup = {(row.pupil_id, row.subject): row for row in existing_rows}

    valid_judgements = {value for value, _label in FOUNDATION_JUDGEMENTS}
    for pupil in pupils:
        for subject_key in subject_keys:
            field = f'judgement_{pupil.id}_{subject_key}'
            if field not in form_data:
                continue  # not on the submitted page
            judgement = (form_data.get(field, '') or '').strip()
            if judgement not in valid_judgements:
                raise FoundationValidationError('Invalid judgement selected.')

            record = existing_lookup.get((pupil.id, subject_key))
            if not record:
                record = FoundationResult(
                    pupil_id=pupil.id,
                    academic_year=academic_year,
                    half_term=half_term,
                    subject=subject_key,
                )
            note_field = f'note_{pupil.id}_{subject_key}'
            if note_field in form_data:
                record.note = (form_data.get(note_field, '') or '').strip() or None
            record.school_id = record.school_id or pupil.school_id
            record.judgement = judgement or None
            record.updated_by_user_id = user_id
            db.session.add(record)


def _half_term_label(half_term: str) -> str:
    return dict(FOUNDATION_HALF_TERMS).get(half_term, half_term)


def build_foundation_subject_rows(classes, academic_year: str, subject: str, half_term: str = 'latest') -> dict:
    """Class rows for one Foundation subject, in the same shape the Subject view already uses.

    ``half_term='latest'`` picks the most recent half term that has any judgement saved for this
    subject among these classes' pupils. Returns ``class_rows``, ``top_pupils`` (everyone judged
    Exceeding, grouped by class) and the ``half_term`` actually used.
    """
    pupils_by_class = {}
    for school_class in classes:
        pupils_by_class[school_class.id] = (
            get_class_pupil_query(school_class, academic_year).filter(Pupil.is_active.is_(True)).order_by(Pupil.last_name, Pupil.first_name).all()
        )
    all_ids = [pupil.id for pupils in pupils_by_class.values() for pupil in pupils]

    if half_term == 'latest':
        used = set()
        if all_ids:
            used = {
                row[0] for row in db.session.query(FoundationResult.half_term).filter(
                    FoundationResult.pupil_id.in_(all_ids), FoundationResult.academic_year == academic_year,
                    FoundationResult.subject == subject, FoundationResult.judgement.in_(JUDGED),
                ).distinct()
            }
        order = [key for key, _label in FOUNDATION_HALF_TERMS]
        half_term = max(used, key=order.index) if used else order[0]

    judgement_by_pupil = {}
    if all_ids:
        for record in FoundationResult.query.filter(
            FoundationResult.pupil_id.in_(all_ids), FoundationResult.academic_year == academic_year,
            FoundationResult.half_term == half_term, FoundationResult.subject == subject,
        ).all():
            judgement_by_pupil[record.pupil_id] = record.judgement

    class_rows, top_pupils = [], []
    for school_class in classes:
        pupils = pupils_by_class[school_class.id]
        counts = Counter(judgement_by_pupil.get(pupil.id) for pupil in pupils)
        scored = counts['Working Towards'] + counts['On Track'] + counts['Exceeding']
        class_rows.append({
            'class_id': school_class.id, 'class_name': school_class.name, 'year_group': school_class.year_group,
            'teacher_name': school_class.teacher.username if school_class.teacher else 'Unassigned',
            'pupil_count': len(pupils), 'active_interventions': 0,
            'subjects': {subject: {
                'working_towards': counts['Working Towards'], 'on_track': counts['On Track'], 'exceeding': counts['Exceeding'],
                'average_percent': None, 'term_label': _half_term_label(half_term) if scored else 'No data',
            }},
        })
        for pupil in pupils:
            if judgement_by_pupil.get(pupil.id) == 'Exceeding':
                top_pupils.append({'pupil_id': pupil.id, 'name': pupil.full_name, 'class_name': school_class.name, 'year_group': school_class.year_group})
    top_pupils.sort(key=lambda p: (p['year_group'], p['class_name'].lower(), p['name'].lower()))
    return {'class_rows': class_rows, 'top_pupils': top_pupils, 'half_term': half_term, 'half_term_label': _half_term_label(half_term)}
