"""Year 6 SATs results summary for the teacher homepage and admin overview.

Reads the simple SATs tracker (``SatsResult``). Each pupil's most recent exam that has a scaled
score is used, separately for Maths, Reading and SPaG. Colour bands match the tracker:
red 99 and below, yellow 100 to 109, green 110 and above.
"""

from __future__ import annotations

from app.models import Pupil, SatsResult

SATS_SUBJECTS = (
    ('maths', 'Maths', 'maths_scaled_score'),
    ('reading', 'Reading', 'reading_scaled_score'),
    ('spag', 'SPaG', 'spag_scaled_score'),
)


def scaled_colour(score: int | None) -> str:
    """'low' (red), 'mid' (yellow), 'high' (green) or '' when there is no score."""
    if score is None:
        return ''
    if score <= 99:
        return 'low'
    if score <= 109:
        return 'mid'
    return 'high'


def _blank() -> dict:
    return {'low': 0, 'mid': 0, 'high': 0, 'entered': 0, 'total_score': 0}


def _finish(counts: dict, pupil_total: int) -> dict:
    entered = counts['entered']
    return {
        'low': counts['low'], 'mid': counts['mid'], 'high': counts['high'], 'entered': entered,
        'missing': max(pupil_total - entered, 0),
        'average': round(counts['total_score'] / entered) if entered else None,
        'high_percent': round(counts['high'] * 100 / entered) if entered else 0,
    }


def build_year6_sats_summary(school_id: int | None, academic_year: str, classes, *, include_pupils: bool = False) -> dict:
    """Summarise SATs scaled scores for the given Year 6 classes of one school.

    Two queries in total (pupils, results), grouped in Python.
    """
    year6 = [c for c in classes if c.year_group == 6 and c.school_id == school_id]
    class_ids = [c.id for c in year6]
    pupils = []
    if school_id is not None and class_ids:
        pupils = (
            Pupil.query.filter(Pupil.school_id == school_id, Pupil.class_id.in_(class_ids), Pupil.is_active.is_(True))
            .order_by(Pupil.last_name, Pupil.first_name).all()
        )
    results = {}
    if pupils:
        for row in SatsResult.query.filter(
            SatsResult.school_id == school_id,
            SatsResult.academic_year == academic_year,
            SatsResult.pupil_id.in_([p.id for p in pupils]),
            SatsResult.exam_number.isnot(None),
        ).order_by(SatsResult.exam_number).all():
            results.setdefault(row.pupil_id, []).append(row)

    totals = {key: _blank() for key, _label, _field in SATS_SUBJECTS}
    per_class = {c.id: {key: _blank() for key, _label, _field in SATS_SUBJECTS} for c in year6}
    pupil_counts = {c.id: 0 for c in year6}
    pupil_rows = []
    latest_exam = None
    for pupil in pupils:
        pupil_counts[pupil.class_id] += 1
        scores = {}
        for key, _label, field in SATS_SUBJECTS:
            score = None
            for row in reversed(results.get(pupil.id, [])):  # newest exam first
                value = getattr(row, field)
                if value is not None:
                    score = value
                    latest_exam = row.exam_number if latest_exam is None else max(latest_exam, row.exam_number)
                    break
            scores[key] = score
            if score is not None:
                for bucket in (totals[key], per_class[pupil.class_id][key]):
                    bucket[scaled_colour(score)] += 1
                    bucket['entered'] += 1
                    bucket['total_score'] += score
        if include_pupils:
            pupil_rows.append({'pupil': pupil, 'scores': scores, 'colours': {k: scaled_colour(v) for k, v in scores.items()}})

    pupil_total = len(pupils)
    return {
        'pupil_total': pupil_total,
        'latest_exam': latest_exam,
        'subjects': [{'key': key, 'label': label, **_finish(totals[key], pupil_total)} for key, label, _f in SATS_SUBJECTS],
        'classes': [
            {'class': c, 'pupil_count': pupil_counts[c.id],
             'subjects': {key: _finish(per_class[c.id][key], pupil_counts[c.id]) for key, _l, _f in SATS_SUBJECTS}}
            for c in year6
        ],
        'pupils': pupil_rows,
    }
