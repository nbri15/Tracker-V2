"""Pupil directory and history routes."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, or_

from app.extensions import db
from app.models import (
    GapQuestion,
    GapScore,
    GapTemplate,
    FoundationResult,
    Intervention,
    PhonicsScore,
    Pupil,
    PupilClassHistory,
    ReceptionTrackerEntry,
    SatsColumnResult,
    SchoolClass,
    SubjectResult,
    TimesTableScore,
    WritingResult,
)
from app.services.pupil_history import build_timeline, progress_table
from app.services import build_academic_year_options, build_pupil_overview_data, format_progress_delta, get_selected_academic_year, progress_theme, summarize_gld_status
from app.utils import demo_filter_classes, demo_filter_pupils, is_demo_user, log_audit_event, require_same_school, teacher_or_admin_required

from . import pupils_bp

BAND_RANK = {'Working Towards': 1, 'WT': 1, 'On Track': 2, 'OT': 2, 'Exceeding': 3, 'EXS': 3, 'GDS': 3, 'Exceeding+': 3}
BAND_THEME = {'Working Towards': 'danger', 'WT': 'danger', 'On Track': 'success', 'OT': 'success', 'Exceeding': 'warning', 'EXS': 'warning', 'GDS': 'warning'}


@pupils_bp.route('')
@login_required
@teacher_or_admin_required
def directory():
    filters = _build_pupil_filters(request.args)
    query = demo_filter_pupils(Pupil.query.join(Pupil.school_class))

    if current_user.is_teacher:
        teacher_class_ids = [school_class.id for school_class in demo_filter_classes(current_user.classes.filter_by(is_active=True)).all()]
        if not teacher_class_ids:
            pupils = []
            return render_template('pupils/list.html', pupils=pupils, filters=filters, class_options=[], year_group_options=[])
        query = query.filter(Pupil.class_id.in_(teacher_class_ids), Pupil.is_active.is_(True))
    else:
        query = _apply_status_filter(query, filters.get('status', 'all'))

    query = _apply_common_filters(query, filters)
    pupils = query.order_by(SchoolClass.year_group, SchoolClass.name, Pupil.last_name, Pupil.first_name).all()

    pupil_ids = [pupil.id for pupil in pupils]
    latest_subject = _latest_subject_snapshots(pupil_ids)

    class_options_query = demo_filter_classes(SchoolClass.query)
    class_options_query = class_options_query.filter(SchoolClass.is_active.is_(True))
    if current_user.is_teacher:
        class_options_query = class_options_query.filter(SchoolClass.teacher_id == current_user.id, SchoolClass.is_active.is_(True))
    class_options = class_options_query.order_by(SchoolClass.year_group, SchoolClass.name).all()
    year_group_options = sorted({school_class.year_group for school_class in class_options})

    return render_template(
        'pupils/list.html',
        pupils=pupils,
        filters=filters,
        latest_subject=latest_subject,
        class_options=class_options,
        year_group_options=year_group_options,
    )


@pupils_bp.route('/<int:pupil_id>', methods=['GET', 'POST'])
@login_required
@teacher_or_admin_required
def profile(pupil_id: int):
    pupil = demo_filter_pupils(Pupil.query.join(Pupil.school_class)).filter(Pupil.id == pupil_id).first_or_404()
    require_same_school(pupil)
    if not _can_view_pupil(pupil):
        abort(403)

    if request.method == 'POST':
        pupil.strengths_notes = request.form.get('strengths_notes', '').strip() or None
        if current_user.can_manage_school:
            pupil.pupil_premium = request.form.get('pupil_premium') == 'on'
            pupil.laps = request.form.get('laps') == 'on'
            pupil.service_child = request.form.get('service_child') == 'on'
            pupil.send = request.form.get('send') == 'on'
        pupil.next_steps_notes = request.form.get('next_steps_notes', '').strip() or None
        pupil.general_notes = request.form.get('general_notes', '').strip() or None
        db.session.add(pupil)
        db.session.commit()
        flash('Pupil notes saved.', 'success')
        return redirect(url_for('pupils.profile', pupil_id=pupil.id))

    selected_year = get_selected_academic_year(request.args.get('academic_year_id'), request.args.get('academic_year'))
    selected_year_id = selected_year.id
    selected_academic_year = selected_year.name
    selected_term = (request.args.get('term') or '').strip().lower() or None
    if selected_term == 'all':
        selected_term = None

    overview_data = build_pupil_overview_data(pupil, selected_academic_year)
    subject_rows = overview_data['tracker']['subject_rows']
    writing_rows = overview_data['tracker']['writing_rows']
    phonics_rows = overview_data['phonics']
    times_tables_rows = overview_data['mtc']
    reception_rows = overview_data['eyfs']['reception_rows']
    foundation_rows = overview_data['eyfs']['foundation_rows']
    sats_column_rows = overview_data['sats']
    intervention_rows = Intervention.query.filter_by(pupil_id=pupil.id).order_by(Intervention.created_at.desc()).all()
    history_rows = PupilClassHistory.query.filter_by(pupil_id=pupil.id).order_by(PupilClassHistory.academic_year.desc()).all()
    selected_history_row = next((row for row in history_rows if row.academic_year == selected_academic_year), None)
    selected_profile_year_group = overview_data.get('year_group')
    selected_profile_class_name = selected_history_row.class_name if selected_history_row else (pupil.school_class.name if pupil.school_class else '—')

    latest_summary, latest_result_rows = _build_selected_latest_summary(pupil.id, selected_academic_year, selected_term)
    latest_foundation_rows = _filter_latest_foundation_rows(pupil.id, selected_academic_year, selected_term)
    _log_profile_assessment_debug(pupil.id, selected_year_id, selected_term, latest_result_rows, len(latest_foundation_rows))
    subject_history_cards = _build_subject_history_cards(subject_rows, writing_rows)
    intervention_summary = {
        'total': len(intervention_rows),
        'active': len([row for row in intervention_rows if row.is_active]),
        'closed': len([row for row in intervention_rows if not row.is_active]),
    }
    latest_intervention_note = next((row.note for row in intervention_rows if row.note), None)
    active_focuses = sorted({row.subject for row in intervention_rows if row.is_active and row.subject})

    missing_data_warnings = []
    if not latest_summary.get('reading', {}).get('band'):
        missing_data_warnings.append('Missing Reading result.')
    if not latest_summary.get('maths', {}).get('band'):
        missing_data_warnings.append('Missing Maths result.')
    if not latest_summary.get('writing', {}).get('band'):
        missing_data_warnings.append('Missing Writing judgement.')

    phonics_view_rows = [
        {
            'academic_year': row.academic_year,
            'column': row.test_column.name if row.test_column else 'Phonics test',
            'score': row.score,
        }
        for row in phonics_rows
    ]
    times_tables_view_rows = [
        {
            'academic_year': row.academic_year,
            'column': row.test_column.name if row.test_column else 'Times tables test',
            'score': row.score,
        }
        for row in times_tables_rows
    ]

    gap_rows = (
        GapScore.query.filter_by(pupil_id=pupil.id)
        .join(GapQuestion, GapScore.question_id == GapQuestion.id)
        .join(GapTemplate, GapQuestion.template_id == GapTemplate.id)
        .order_by(GapScore.updated_at.desc())
        .all()
    )

    return render_template(
        'pupils/profile.html',
        pupil=pupil,
        can_archive=_can_archive_pupil(pupil),
        can_restore=current_user.can_manage_school and pupil.is_archived,
        latest_summary=latest_summary,
        subject_history_cards=subject_history_cards,
        subject_rows=subject_rows,
        writing_rows=writing_rows,
        phonics_rows=phonics_view_rows,
        times_tables_rows=times_tables_view_rows,
        reception_rows=reception_rows,
        foundation_history=_build_foundation_history(foundation_rows),
        latest_foundation=_latest_foundation_by_subject(latest_foundation_rows),
        sats_column_rows=sats_column_rows,
        gld_status=summarize_gld_status(reception_rows),
        intervention_rows=intervention_rows,
        intervention_summary=intervention_summary,
        latest_intervention_note=latest_intervention_note,
        active_focuses=active_focuses,
        history_rows=history_rows,
        missing_data_warnings=missing_data_warnings,
        academic_year_options=build_academic_year_options(),
        selected_year_id=selected_year_id,
        selected_term=selected_term or '',
        selected_academic_year=selected_academic_year,
        selected_profile_year_group=selected_profile_year_group,
        selected_profile_class_name=selected_profile_class_name,
        gap_rows=gap_rows,
        timeline=build_timeline(*_history_inputs(pupil, intervention_rows, history_rows), SUBJECT_LABELS),
    )



SUBJECT_LABELS = {'maths': 'Maths', 'reading': 'Reading', 'spag': 'SPaG'}


def _history_inputs(pupil, interventions=None, class_history=None):
    """Plain dicts for the pupil history helpers (results, support, class moves)."""
    from app.services.intervention_impact import outcomes_for
    rows = (SubjectResult.query.filter(SubjectResult.pupil_id == pupil.id, SubjectResult.school_id == pupil.school_id,
                                       SubjectResult.subject.in_(list(SUBJECT_LABELS)), SubjectResult.combined_percent.isnot(None))
            .order_by(SubjectResult.updated_at, SubjectResult.id).all())
    results = [{'subject': r.subject, 'academic_year': r.academic_year, 'term': r.term, 'percent': r.combined_percent, 'band': r.band_label} for r in rows]
    if interventions is None:
        interventions = Intervention.query.filter_by(pupil_id=pupil.id).order_by(Intervention.created_at.desc()).all()
    outcomes = outcomes_for(interventions)
    supports = []
    for record in interventions:
        outcome = outcomes.get(record.id) or {}
        supports.append({'academic_year': record.academic_year, 'term': record.term, 'subject': record.subject,
                         'programmes': [p.name for p in record.programmes], 'active': bool(record.is_active),
                         'status_label': outcome.get('status_label'), 'change': outcome.get('change')})
    if class_history is None:
        class_history = PupilClassHistory.query.filter_by(pupil_id=pupil.id).all()
    moves = [{'academic_year': h.academic_year, 'class_name': h.class_name, 'year_group': h.year_group} for h in class_history]
    return results, supports, moves


@pupils_bp.route('/<int:pupil_id>/progress-report.pdf')
@login_required
@teacher_or_admin_required
def progress_report(pupil_id: int):
    """One-page, parent-friendly progress report (PDF). Same access rules as the profile page."""
    from weasyprint import HTML
    from flask import make_response
    pupil = demo_filter_pupils(Pupil.query.join(Pupil.school_class)).filter(Pupil.id == pupil_id).first_or_404()
    require_same_school(pupil)
    if not _can_view_pupil(pupil):
        abort(403)
    results, supports, _ = _history_inputs(pupil)
    columns, rows = progress_table(results, list(SUBJECT_LABELS), last=6)
    current_support = [s for s in supports if s['active']]
    html = render_template(
        'exports/pupil_progress_report.html', pupil=pupil, columns=columns, rows=rows, labels=SUBJECT_LABELS,
        support=current_support, generated_at=datetime.now(timezone.utc),
        year_group=pupil.school_class.year_group if pupil.school_class else None)
    pdf = HTML(string=html, base_url=request.url_root).write_pdf()
    log_audit_event('pupil_progress_report_downloaded', 'pupil', pupil.id, school_id=pupil.school_id, details=None)
    db.session.commit()  # log_audit_event only queues the entry; without this it is lost
    response = make_response(pdf)
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename={pupil.full_name.replace(" ", "_").lower()}-progress-report.pdf'
    return response


def _row_has_result(row) -> bool:
    """True when a result row holds a real result (score, percentage or band), not a blank placeholder."""
    if hasattr(row, 'combined_percent'):  # subject result
        return bool(row.band_label) or row.combined_percent is not None  # a lone zero score is a placeholder, not a result
    return bool(getattr(row, 'band', None))  # writing judgement


def _latest_term_row(query, term_attr='term'):
    rows = query.all()
    # Blank placeholder rows (e.g. an empty Summer row) must not hide an earlier term's real result.
    rows = [row for row in rows if _row_has_result(row)] or rows
    if not rows:
        return None
    return sorted(rows, key=lambda row: (_term_rank(getattr(row, term_attr)), row.updated_at), reverse=True)[0]


def _build_selected_latest_summary(pupil_id: int, academic_year: str, selected_term: str | None) -> tuple[dict, dict]:
    latest_rows = {}
    summary = {}
    for subject in ['reading', 'maths', 'spag']:
        query = SubjectResult.query.filter_by(pupil_id=pupil_id, academic_year=academic_year, subject=subject)
        if selected_term:
            query = query.filter(SubjectResult.term == selected_term)
        row = _latest_term_row(query)
        latest_rows[subject] = row
        summary[subject] = _selected_subject_payload(row)

    writing_query = WritingResult.query.filter_by(pupil_id=pupil_id, academic_year=academic_year)
    if selected_term:
        writing_query = writing_query.filter(WritingResult.term == selected_term)
    writing_row = _latest_term_row(writing_query)
    latest_rows['writing'] = writing_row
    summary['writing'] = _selected_writing_payload(writing_row)

    available_bands = [payload.get('band') for key, payload in summary.items() if key != 'overall' and payload.get('band')]
    if not available_bands:
        overall_label = None
    elif any(_is_working_towards(band) for band in available_bands):
        overall_label = 'Needs support'
    else:
        overall_label = 'On track'
    summary['overall'] = {
        'band': overall_label,
        'display': overall_label or '—',
        'band_theme': 'danger' if overall_label == 'Needs support' else ('success' if overall_label else 'secondary'),
        'rank': 1 if overall_label == 'Needs support' else (2 if overall_label else None),
    }
    return summary, latest_rows


def _selected_subject_payload(row: SubjectResult | None) -> dict:
    if row is None:
        return {'band': None, 'display': '—', 'band_theme': 'secondary'}
    percent = f'{row.combined_percent:.1f}%' if row.combined_percent is not None else '—'
    band = row.band_label or '—'
    term = (row.term or '').title()
    return {
        'band': row.band_label,
        'display': f'{percent} — {band} ({term})',
        'band_theme': BAND_THEME.get(row.band_label or '', 'secondary'),
        'rank': BAND_RANK.get(row.band_label) if row.band_label else None,
        'current_percent': row.combined_percent,
    }


def _selected_writing_payload(row: WritingResult | None) -> dict:
    if row is None:
        return {'band': None, 'display': '—', 'band_theme': 'secondary'}
    term = (row.term or '').title()
    # Writing is stored as working_towards / expected / greater_depth; show the same labels as the other subjects.
    label = {'working_towards': 'Working Towards', 'expected': 'On Track', 'greater_depth': 'Exceeding'}.get(row.band, row.band)
    return {
        'band': label,
        'display': f'{label} ({term})',
        'band_theme': BAND_THEME.get(label or '', 'secondary'),
        'rank': BAND_RANK.get(label) if label else None,
    }


def _is_working_towards(band: str | None) -> bool:
    return (band or '').strip().lower() in {'working towards', 'working toward', 'wt', 'below', 'below expected'}


def _filter_latest_foundation_rows(pupil_id: int, academic_year: str, selected_term: str | None) -> list[FoundationResult]:
    query = FoundationResult.query.filter_by(pupil_id=pupil_id, academic_year=academic_year)
    rows = query.all()
    if not rows:
        return []
    if selected_term:
        rows = [row for row in rows if (row.half_term or '').lower().startswith(f'{selected_term}_')]
        if not rows:
            return []
    latest_half_term = max((row.half_term for row in rows), key=_half_term_rank)
    return [row for row in rows if row.half_term == latest_half_term]


def _log_profile_assessment_debug(pupil_id: int, selected_year_id: int | str | None, selected_term: str | None, latest_rows: dict, foundation_count: int) -> None:
    current_app.logger.debug(
        'pupil summary assessment lookup pupil_id=%s selected_year_id=%s selected_term=%s maths row found=%s reading row found=%s spag row found=%s writing row found=%s foundation rows count=%s',
        pupil_id,
        selected_year_id,
        selected_term or 'latest',
        bool(latest_rows.get('maths')),
        bool(latest_rows.get('reading')),
        bool(latest_rows.get('spag')),
        bool(latest_rows.get('writing')),
        foundation_count,
    )


@pupils_bp.route('/api/pupil-profile/quick-save', methods=['POST'])
@login_required
@teacher_or_admin_required
def quick_save_profile():
    data = request.get_json(silent=True) or {}
    try:
        pupil_id = int(data.get('record_id') or 0)
    except (TypeError, ValueError):
        return {'ok': False}, 400
    pupil = demo_filter_pupils(Pupil.query.join(Pupil.school_class)).filter(Pupil.id == pupil_id).first_or_404()
    require_same_school(pupil)
    if not _can_view_pupil(pupil):
        return {'ok': False}, 403
    field = (data.get('field') or '').strip()
    allowed = {'strengths_notes', 'next_steps_notes', 'general_notes', 'pupil_premium', 'laps', 'service_child', 'send'}
    if field not in allowed:
        return {'ok': False}, 400
    if field in {'pupil_premium', 'laps', 'service_child', 'send'} and not current_user.can_manage_school:
        return {'ok': False}, 403
    value = data.get('value')
    setattr(pupil, field, bool(value) if field in {'pupil_premium','laps','service_child','send'} else ((value or '').strip() or None))
    db.session.add(pupil); db.session.commit()
    return {'ok': True}
@pupils_bp.route('/<int:pupil_id>/archive', methods=['POST'])
@login_required
@teacher_or_admin_required
def archive(pupil_id: int):
    if is_demo_user():
        flash('This action is disabled in Demo Mode.', 'warning')
        return redirect(url_for('pupils.profile', pupil_id=pupil_id))
    pupil = demo_filter_pupils(Pupil.query.join(Pupil.school_class)).filter(Pupil.id == pupil_id).first_or_404()
    require_same_school(pupil)
    if not _can_archive_pupil(pupil):
        abort(403)
    if pupil.is_archived:
        flash(f'{pupil.full_name} is already archived.', 'info')
        return _redirect_to_pupil_source(pupil.id)

    archive_reason = request.form.get('archive_reason', '').strip() or 'Archived by admin'
    now = datetime.now(timezone.utc)
    pupil.is_active = False
    pupil.is_archived = True
    pupil.archived_at = now
    pupil.archived_by_user_id = current_user.id
    pupil.archive_reason = archive_reason
    db.session.add(pupil)
    log_audit_event(
        action='pupil_archived',
        target_type='pupil',
        target_id=pupil.id,
        school_id=pupil.school_id,
        details=f'reason={archive_reason}',
    )
    db.session.commit()
    flash(f'{pupil.full_name} has been archived.', 'success')
    return _redirect_to_pupil_source(pupil.id)


@pupils_bp.route('/<int:pupil_id>/restore', methods=['POST'])
@login_required
@teacher_or_admin_required
def restore(pupil_id: int):
    if is_demo_user():
        flash('This action is disabled in Demo Mode.', 'warning')
        return redirect(url_for('pupils.profile', pupil_id=pupil_id))
    pupil = demo_filter_pupils(Pupil.query.join(Pupil.school_class)).filter(Pupil.id == pupil_id).first_or_404()
    require_same_school(pupil)
    if not current_user.can_manage_school:
        abort(403)
    if not pupil.is_archived:
        flash(f'{pupil.full_name} is already active.', 'info')
        return _redirect_to_pupil_source(pupil.id)

    pupil.is_active = True
    pupil.is_archived = False
    pupil.archived_at = None
    pupil.archived_by_user_id = None
    pupil.archive_reason = None
    db.session.add(pupil)
    log_audit_event(
        action='pupil_restored',
        target_type='pupil',
        target_id=pupil.id,
        school_id=pupil.school_id,
    )
    db.session.commit()
    flash(f'{pupil.full_name} has been restored to active lists.', 'success')
    return _redirect_to_pupil_source(pupil.id)


def _build_pupil_filters(args) -> dict:
    return {
        'search': (args.get('search') or '').strip(),
        'class_id': (args.get('class_id') or '').strip(),
        'year_group': (args.get('year_group') or '').strip(),
        'gender': (args.get('gender') or 'all').strip() or 'all',
        'pp': (args.get('pp') or 'all').strip() or 'all',
        'laps': (args.get('laps') or 'all').strip() or 'all',
        'service_child': (args.get('service_child') or 'all').strip() or 'all',
        'send': (args.get('send') or 'all').strip() or 'all',
        'status': (args.get('status') or 'current').strip() or 'current',
    }


def _apply_common_filters(query, filters: dict):
    if filters.get('class_id') and filters['class_id'].isdigit():
        query = query.filter(Pupil.class_id == int(filters['class_id']))
    if filters.get('year_group') and filters['year_group'].isdigit():
        query = query.filter(SchoolClass.year_group == int(filters['year_group']))

    gender = filters.get('gender')
    if gender and gender != 'all':
        query = query.filter(func.lower(Pupil.gender) == gender.lower())

    for key, field in (
        ('pp', Pupil.pupil_premium),
        ('laps', Pupil.laps),
        ('service_child', Pupil.service_child),
        ('send', Pupil.send),
    ):
        value = filters.get(key)
        if value == 'yes':
            query = query.filter(field.is_(True))
        elif value == 'no':
            query = query.filter(or_(field.is_(False), field.is_(None)))

    search = filters.get('search', '')
    if search:
        lowered = search.lower()
        term = f'%{lowered}%'
        query = query.filter(
            or_(
                func.lower(Pupil.first_name).like(term),
                func.lower(Pupil.last_name).like(term),
                func.lower(Pupil.first_name + ' ' + Pupil.last_name).like(term),
            )
        )
    return query


def _apply_status_filter(query, status: str):
    normalized = (status or 'all').lower()
    if normalized in {'current', 'active'}:
        return query.filter(Pupil.is_archived.is_(False))
    if normalized == 'archived':
        return query.filter(Pupil.is_archived.is_(True))
    if normalized == 'previous':
        return query.filter(Pupil.is_archived.is_(False), Pupil.class_history.any())
    return query


def _can_view_pupil(pupil: Pupil) -> bool:
    if current_user.can_manage_school:
        return True
    teacher_class_ids = {school_class.id for school_class in demo_filter_classes(current_user.classes.filter_by(is_active=True)).all()}
    return not pupil.is_archived and pupil.class_id in teacher_class_ids


def _can_archive_pupil(pupil: Pupil) -> bool:
    return current_user.can_manage_school


def _redirect_to_pupil_source(pupil_id: int):
    next_url = (request.form.get('next') or '').strip()
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect(url_for('pupils.profile', pupil_id=pupil_id))


def _term_rank(term: str) -> int:
    mapping = {'autumn': 1, 'spring': 2, 'summer': 3}
    return mapping.get((term or '').lower(), 0)


def _half_term_rank(half_term: str) -> int:
    mapping = {'autumn_1': 1, 'autumn_2': 2, 'spring_1': 3, 'spring_2': 4, 'summer_1': 5, 'summer_2': 6}
    return mapping.get((half_term or '').lower(), 0)


def _half_term_label(half_term: str) -> str:
    labels = {
        'autumn_1': 'Autumn 1',
        'autumn_2': 'Autumn 2',
        'spring_1': 'Spring 1',
        'spring_2': 'Spring 2',
        'summer_1': 'Summer 1',
        'summer_2': 'Summer 2',
    }
    return labels.get(half_term, (half_term or '').replace('_', ' ').title())


def _build_foundation_history(rows: list[FoundationResult]) -> list[dict]:
    from app.services.foundation import FOUNDATION_SUBJECTS

    labels = dict(FOUNDATION_SUBJECTS)
    grouped = defaultdict(lambda: defaultdict(dict))
    for row in sorted(rows, key=lambda item: [key for key, _label in FOUNDATION_SUBJECTS].index(item.subject) if item.subject in labels else 99):
        grouped[row.academic_year][row.half_term][labels.get(row.subject, row.subject.replace('_', ' ').title())] = row.judgement

    ordered = []
    for academic_year in sorted(grouped.keys(), reverse=True):
        half_terms = grouped[academic_year]
        ordered_half_terms = sorted(
            half_terms.items(),
            key=lambda item: _half_term_rank(item[0]),
            reverse=True,
        )
        ordered.append(
            {
                'academic_year': academic_year,
                'half_terms': [
                    {'half_term_key': half_term_key, 'half_term_label': _half_term_label(half_term_key), 'subjects': subjects}
                    for half_term_key, subjects in ordered_half_terms
                ],
            }
        )
    return ordered


def _latest_foundation_by_subject(rows: list[FoundationResult]) -> list[dict]:
    from app.services.foundation import FOUNDATION_SUBJECTS

    labels = dict(FOUNDATION_SUBJECTS)
    latest_by_subject = {}
    for row in sorted(rows, key=lambda item: (item.academic_year, _half_term_rank(item.half_term), item.updated_at), reverse=True):
        if row.judgement and row.subject not in latest_by_subject:  # "Not assessed" never hides a real judgement
            latest_by_subject[row.subject] = row
    return [
        {
            'subject': labels.get(key, key.replace('_', ' ').title()),
            'judgement': value.judgement,
            'half_term': _half_term_label(value.half_term),
            'academic_year': value.academic_year,
        }
        for key, value in sorted(latest_by_subject.items())
    ]


def _latest_subject_snapshots(pupil_ids: list[int]) -> dict[int, dict]:
    if not pupil_ids:
        return {}
    snapshots: dict[int, dict] = defaultdict(dict)

    for result in SubjectResult.query.filter(SubjectResult.pupil_id.in_(pupil_ids), SubjectResult.subject.in_(['reading', 'maths'])).all():
        if not _row_has_result(result):
            continue  # a blank row for a later term must not hide an earlier term's real result
        existing = snapshots[result.pupil_id].get(result.subject)
        result_key = (result.academic_year, _term_rank(result.term), result.updated_at)
        if not existing or result_key > existing['key']:
            snapshots[result.pupil_id][result.subject] = {'band': result.band_label, 'key': result_key}

    for result in WritingResult.query.filter(WritingResult.pupil_id.in_(pupil_ids)).all():
        if not _row_has_result(result):
            continue
        existing = snapshots[result.pupil_id].get('writing')
        result_key = (result.academic_year, _term_rank(result.term), result.updated_at)
        if not existing or result_key > existing['key']:
            snapshots[result.pupil_id]['writing'] = {'band': result.band, 'key': result_key}

    flattened: dict[int, dict] = {}
    for pupil_id, subject_map in snapshots.items():
        flattened[pupil_id] = {subject: payload['band'] for subject, payload in subject_map.items()}
    return flattened


def _build_latest_summary(subject_rows: list[SubjectResult], writing_rows: list[WritingResult]) -> dict:
    latest_by_subject: dict[str, SubjectResult] = {}
    previous_by_subject: dict[str, SubjectResult] = {}

    ordered_subject_rows = sorted(subject_rows, key=lambda row: (row.academic_year, _term_rank(row.term), row.updated_at), reverse=True)
    for row in ordered_subject_rows:
        bucket = latest_by_subject if row.subject not in latest_by_subject else previous_by_subject
        if row.subject not in bucket:
            bucket[row.subject] = row

    ordered_writing = sorted(writing_rows, key=lambda row: (row.academic_year, _term_rank(row.term), row.updated_at), reverse=True)
    latest_writing = ordered_writing[0] if ordered_writing else None
    previous_writing = ordered_writing[1] if len(ordered_writing) > 1 else None

    summary = {}
    for subject in ['reading', 'maths', 'spag']:
        latest = latest_by_subject.get(subject)
        previous = previous_by_subject.get(subject)
        summary[subject] = _subject_summary_payload(latest, previous)

    summary['writing'] = _summary_payload(latest_writing.band if latest_writing else None, previous_writing.band if previous_writing else None)

    available_ranks = [payload['rank'] for payload in summary.values() if payload.get('rank')]
    previous_ranks = [payload['previous_rank'] for payload in summary.values() if payload.get('previous_rank')]
    overall_rank = round(sum(available_ranks) / len(available_ranks), 2) if available_ranks else None
    previous_rank = round(sum(previous_ranks) / len(previous_ranks), 2) if previous_ranks else None
    summary['overall'] = _summary_payload(_rank_to_band(overall_rank), _rank_to_band(previous_rank))
    return summary


def _summary_payload(current_band: str | None, previous_band: str | None) -> dict:
    current_rank = BAND_RANK.get(current_band) if current_band else None
    previous_rank = BAND_RANK.get(previous_band) if previous_band else None
    delta = None
    direction = 'same'
    if current_rank is not None and previous_rank is not None:
        delta = current_rank - previous_rank
        if delta > 0:
            direction = 'up'
        elif delta < 0:
            direction = 'down'
    arrow = {'up': '↑', 'same': '→', 'down': '↓'}[direction]
    delta_label = f"{delta:+.0f}" if delta is not None else '0'
    return {
        'band': current_band,
        'previous_band': previous_band,
        'rank': current_rank,
        'previous_rank': previous_rank,
        'direction': direction,
        'arrow': arrow,
        'delta_label': delta_label,
        'band_theme': BAND_THEME.get(current_band or '', 'secondary'),
        'progress_theme': {'up': 'success', 'same': 'warning', 'down': 'danger'}[direction],
    }


def _subject_summary_payload(current_row: SubjectResult | None, previous_row: SubjectResult | None) -> dict:
    payload = _summary_payload(current_row.band_label if current_row else None, previous_row.band_label if previous_row else None)
    current_percent = current_row.combined_percent if current_row else None
    previous_percent = previous_row.combined_percent if previous_row else None
    delta = (
        current_percent - previous_percent
        if current_percent is not None and previous_percent is not None
        else None
    )
    theme = progress_theme(delta)
    payload.update(
        {
            'current_percent': current_percent,
            'previous_percent': previous_percent,
            'progress_label': format_progress_delta(delta),
            'progress_theme': {'up': 'success', 'flat': 'warning', 'down': 'danger'}.get(theme, None),
        }
    )
    return payload


def _rank_to_band(rank: float | None) -> str | None:
    if rank is None:
        return None
    if rank < 1.5:
        return 'Working Towards'
    if rank < 2.5:
        return 'On Track'
    return 'Exceeding'


def _build_subject_history_cards(subject_rows: list[SubjectResult], writing_rows: list[WritingResult]) -> dict[str, list[dict]]:
    cards: dict[str, list[dict]] = {key: [] for key in ['maths', 'reading', 'spag', 'writing']}
    ordered_subject_rows = sorted(
        subject_rows,
        key=lambda row: (row.academic_year, _term_rank(row.term), row.updated_at),
        reverse=True,
    )
    for row in ordered_subject_rows:
        if row.subject not in cards:
            continue
        cards[row.subject].append(
            {
                'academic_year': row.academic_year,
                'term': row.term,
                'percentage': row.combined_percent,
                'band': row.band_label,
                'assessment_year_group': row.assessment_year_group,
                'rank': BAND_RANK.get(row.band_label) if row.band_label else None,
                'band_theme': BAND_THEME.get(row.band_label or '', 'secondary'),
            }
        )

    ordered_writing_rows = sorted(
        writing_rows,
        key=lambda row: (row.academic_year, _term_rank(row.term), row.updated_at),
        reverse=True,
    )
    for row in ordered_writing_rows:
        cards['writing'].append(
            {
                'academic_year': row.academic_year,
                'term': row.term,
                'percentage': None,
                'band': row.band,
                'assessment_year_group': None,
                'rank': BAND_RANK.get(row.band) if row.band else None,
                'band_theme': BAND_THEME.get(row.band or '', 'secondary'),
            }
        )

    for rows in cards.values():
        for index, row in enumerate(rows):
            previous = rows[index + 1] if index + 1 < len(rows) else None
            delta = None
            if row['percentage'] is not None and previous and previous.get('percentage') is not None:
                delta = row['percentage'] - previous['percentage']
            elif row['percentage'] is None and row['rank'] is not None and previous and previous.get('rank') is not None:
                delta = row['rank'] - previous['rank']
            theme = progress_theme(delta)
            row['progress_label'] = format_progress_delta(delta)
            row['progress_theme'] = {'up': 'success', 'flat': 'warning', 'down': 'danger'}.get(theme, None)
    return cards
