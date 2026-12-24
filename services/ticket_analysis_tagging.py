"""Tagging System — major/minor catalog and Tag_Tickets persistence."""
from __future__ import annotations

import logging

from django.db import IntegrityError, transaction

from .models import TagMajorOption, TagMinorOption, TagTicket, TicketAnalysis, WorkGroup
from .ticket_analysis_lookup import find_ticket_analysis_record, normalize_ticket_id

logger = logging.getLogger(__name__)

DEFAULT_TAG_MAJOR_MINOR = {
    'Ticket Type': ['VMR', 'PMR', 'NR', 'OCP', 'OSR'],
    'Request Type': ['VM Request', 'PM Request', 'Keyhan Request', 'Release Resource'],
    'Domain Category': ['Search', 'Payment', 'Security', 'Network', 'Datacenter'],
}


def format_tag_identify(tag_id: int) -> str:
    return f'TG-{int(tag_id):03d}'


def parse_tag_score(raw):
    """Return float score, None if empty, or raise ValueError."""
    if raw is None or str(raw).strip() == '':
        return None
    value = float(str(raw).strip())
    if value != value:  # NaN
        raise ValueError('invalid score')
    return value


def used_major_option_ids_for_ticket(ticket_id: str) -> set:
    tid = normalize_ticket_id(ticket_id or '')
    if not tid:
        return set()
    return set(
        TagTicket.objects.filter(ticket_id=tid).values_list('major_option_id', flat=True)
    )


def ensure_default_tag_options():
    """Idempotent seed for major/minor tag catalog."""
    for major_idx, (major_name, minors) in enumerate(DEFAULT_TAG_MAJOR_MINOR.items()):
        major, _ = TagMajorOption.objects.get_or_create(
            name=major_name,
            defaults={'sort_order': major_idx, 'is_active': True},
        )
        if not major.is_active:
            major.is_active = True
            major.sort_order = major_idx
            major.save(update_fields=['is_active', 'sort_order'])
        for minor_idx, minor_name in enumerate(minors):
            TagMinorOption.objects.get_or_create(
                major=major,
                name=minor_name,
                defaults={'sort_order': minor_idx, 'is_active': True},
            )


def _user_work_group_ids(user) -> set:
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    cached = getattr(user, '_ta_work_group_ids', None)
    if cached is not None:
        return cached
    from .models import WorkGroupUser
    ids = set(
        WorkGroupUser.objects.filter(
            user=user,
            work_group__is_active=True,
        ).values_list('work_group_id', flat=True)
    )
    user._ta_work_group_ids = ids
    return ids


def _minor_visible_to_user(minor: TagMinorOption, user, *, admin=False) -> bool:
    if admin:
        return True
    wg_ids = list(minor.work_groups.filter(is_active=True).values_list('pk', flat=True))
    if not wg_ids:
        return True
    return bool(_user_work_group_ids(user) & set(wg_ids))


def _minor_to_dict(minor: TagMinorOption) -> dict:
    work_groups = [
        {'id': wg.pk, 'name': wg.group_name}
        for wg in minor.work_groups.filter(is_active=True).order_by('group_name')
    ]
    return {
        'id': minor.id,
        'name': minor.name,
        'sort_order': minor.sort_order,
        'selection_mode': minor.selection_mode or TagMinorOption.SELECTION_SINGLE,
        'default_score': minor.default_score,
        'work_group_ids': [wg['id'] for wg in work_groups],
        'work_groups': work_groups,
    }


def _major_is_multiple(major: TagMajorOption) -> bool:
    return (major.selection_mode or TagMajorOption.SELECTION_SINGLE) == TagMajorOption.SELECTION_MULTIPLE


def _minor_is_multiple(minor: TagMinorOption) -> bool:
    return (minor.selection_mode or TagMinorOption.SELECTION_SINGLE) == TagMinorOption.SELECTION_MULTIPLE


def build_tag_cascade_map(user=None, *, admin=False):
    """{major_name: [minor_name, ...]} for client cascade."""
    if user is not None and not admin:
        admin = _admin_ok(user)
    result = {}
    majors = TagMajorOption.objects.filter(is_active=True).prefetch_related(
        'minor_options__work_groups',
    ).order_by('sort_order', 'name')
    for major in majors:
        minors = []
        for minor in major.minor_options.filter(is_active=True).order_by('sort_order', 'name'):
            if _minor_visible_to_user(minor, user, admin=admin):
                minors.append(minor.name)
        if minors:
            result[major.name] = minors
    return result


def list_work_groups_for_tag_admin():
    return [
        {'id': wg.pk, 'name': wg.group_name}
        for wg in WorkGroup.objects.filter(is_active=True).order_by('group_name')
    ]


def list_tag_comment_filter_entries(limit=2000):
    """Tag comments from Tagging System (TagTicket) with major/minor linkage."""
    seen = set()
    entries = []
    qs = TagTicket.objects.exclude(comment='').values_list(
        'comment', 'major_option_id', 'minor_option_id',
    )
    for raw_comment, major_id, minor_id in qs:
        text = (raw_comment or '').strip()
        if not text:
            continue
        dedupe_key = (text.casefold(), major_id, minor_id)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        entries.append({
            'value': text,
            'label': text if len(text) <= 120 else (text[:117] + '…'),
            'major_option_id': major_id,
            'minor_option_id': minor_id,
        })
    entries.sort(
        key=lambda item: (
            item['value'].casefold(),
            item['major_option_id'] or 0,
            item['minor_option_id'] or 0,
        ),
    )
    if limit:
        entries = entries[:limit]
    return entries


def list_tag_comment_filter_options(
    major_option_id=None,
    minor_option_id=None,
    limit=500,
):
    """Distinct comment texts for optional major/minor scope (API or server use)."""
    qs = TagTicket.objects.exclude(comment='')
    if major_option_id is not None:
        qs = qs.filter(major_option_id=major_option_id)
    if minor_option_id is not None:
        qs = qs.filter(minor_option_id=minor_option_id)
    seen = {}
    for raw in qs.values_list('comment', flat=True):
        text = (raw or '').strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen[key] = text
    ordered = sorted(seen.values(), key=lambda s: s.casefold())
    if limit:
        ordered = ordered[:limit]
    return [
        {
            'value': text,
            'label': text if len(text) <= 120 else (text[:117] + '…'),
        }
        for text in ordered
    ]


def _safe_tag_comment_filter_entries():
    try:
        return list_tag_comment_filter_entries()
    except Exception as exc:
        logger.warning('Tag comment filter options unavailable: %s', exc)
        return []


def build_tag_options_payload(user=None, *, admin=False, include_comments=True):
    """Full option tree with ids for admin UI."""
    if user is not None and not admin:
        admin = _admin_ok(user)
    majors = []
    cascade_map = {}
    for major in TagMajorOption.objects.filter(is_active=True).prefetch_related(
        'minor_options__work_groups',
    ).order_by('sort_order', 'name'):
        minors = []
        minor_names = []
        for minor in major.minor_options.filter(is_active=True).order_by('sort_order', 'name'):
            if admin or _minor_visible_to_user(minor, user, admin=False):
                minors.append(_minor_to_dict(minor))
                minor_names.append(minor.name)
        if minor_names:
            cascade_map[major.name] = minor_names
        majors.append({
            'id': major.id,
            'name': major.name,
            'sort_order': major.sort_order,
            'selection_mode': major.selection_mode or TagMajorOption.SELECTION_SINGLE,
            'minors': minors,
        })
    payload = {
        'majors': majors,
        'cascade_map': cascade_map,
        'tag_comments': _safe_tag_comment_filter_entries() if include_comments else [],
    }
    if admin:
        payload['work_groups'] = list_work_groups_for_tag_admin()
    return payload


def tag_ticket_to_dict(row: TagTicket) -> dict:
    return {
        'tag_id': row.tag_id,
        'tag_identify': row.tag_identify,
        'ticket_id': row.ticket_id,
        'analysis_id': row.analysis_id,
        'major_tag': row.major_tag,
        'minor_tag': row.minor_tag,
        'major_option_id': row.major_option_id,
        'minor_option_id': row.minor_option_id,
        'score': row.score,
        'comment': row.comment or '',
        'created_at': row.created_at.isoformat() if row.created_at else '',
        'created_by': (
            (row.created_by.get_full_name() or row.created_by.username)
            if row.created_by else '—'
        ),
    }


def list_tags_for_ticket(ticket_id: str = '', analysis_id=None):
    qs = TagTicket.objects.select_related(
        'major_option', 'minor_option', 'created_by',
    ).order_by('-tag_id')
    tid = normalize_ticket_id(ticket_id or '')
    if analysis_id:
        try:
            aid = int(analysis_id)
            qs = qs.filter(analysis_id=aid)
        except (TypeError, ValueError):
            pass
    elif tid:
        qs = qs.filter(ticket_id=tid)
    else:
        return []
    return [tag_ticket_to_dict(r) for r in qs]


@transaction.atomic
def create_tag_ticket(
    *,
    ticket_id: str,
    major_option_id,
    minor_option_id,
    user,
    analysis_id=None,
    score=None,
    comment='',
):
    tid = normalize_ticket_id(ticket_id or '')
    if not tid:
        return None, 'Ticket ID is required.'

    try:
        major = TagMajorOption.objects.get(pk=int(major_option_id), is_active=True)
    except (TagMajorOption.DoesNotExist, TypeError, ValueError):
        return None, 'Invalid Major Tag.'

    if not _major_is_multiple(major) and TagTicket.objects.filter(ticket_id=tid, major_option=major).exists():
        existing = TagTicket.objects.filter(ticket_id=tid, major_option=major).first()
        minor_label = existing.minor_tag if existing else 'another'
        return None, (
            f'This ticket already has a tag under major "{major.name}" '
            f'({minor_label}). This major tag allows only one value per ticket.'
        )

    try:
        minor = TagMinorOption.objects.prefetch_related('work_groups').get(
            pk=int(minor_option_id),
            major=major,
            is_active=True,
        )
    except (TagMinorOption.DoesNotExist, TypeError, ValueError):
        return None, 'Invalid Minor Tag for the selected Major Tag.'

    if not _minor_is_multiple(minor) and TagTicket.objects.filter(
        ticket_id=tid,
        major_option=major,
        minor_option=minor,
    ).exists():
        return None, (
            f'This ticket already has "{minor.name}" under major "{major.name}". '
            'This minor tag allows only one value per ticket.'
        )

    if not _minor_visible_to_user(minor, user, admin=_admin_ok(user)):
        return None, 'You do not have access to this minor tag.'

    try:
        parsed_score = parse_tag_score(score)
    except (TypeError, ValueError):
        return None, 'Score must be a valid number.'
    if parsed_score is None and minor.default_score is not None:
        parsed_score = minor.default_score

    analysis = None
    if analysis_id:
        try:
            analysis = TicketAnalysis.objects.filter(pk=int(analysis_id)).first()
        except (TypeError, ValueError):
            analysis = None
    if not analysis:
        analysis = find_ticket_analysis_record(tid)

    row = TagTicket(
        tag_identify='',
        ticket_id=tid,
        analysis=analysis,
        major_option=major,
        minor_option=minor,
        major_tag=major.name,
        minor_tag=minor.name,
        score=parsed_score,
        comment=(comment or '').strip(),
        created_by=user if user and user.is_authenticated else None,
    )
    try:
        row.save()
    except IntegrityError:
        return None, 'Could not save tag — a duplicate may already exist.'
    row.tag_identify = format_tag_identify(row.tag_id)
    row.save(update_fields=['tag_identify'])
    return tag_ticket_to_dict(row), None


@transaction.atomic
def update_tag_ticket(
    *,
    tag_id,
    user,
    minor_option_id=None,
    score=None,
    comment=None,
    score_provided=False,
    comment_provided=False,
):
    if not _admin_ok(user):
        return None, 'Admin permission required.'
    try:
        row = TagTicket.objects.select_related('major_option', 'minor_option').get(pk=int(tag_id))
    except (TagTicket.DoesNotExist, TypeError, ValueError):
        return None, 'Tag not found.'

    if minor_option_id is not None and str(minor_option_id).strip() != '':
        try:
            minor = TagMinorOption.objects.prefetch_related('work_groups').get(
                pk=int(minor_option_id),
                major=row.major_option,
                is_active=True,
            )
        except (TagMinorOption.DoesNotExist, TypeError, ValueError):
            return None, 'Invalid Minor Tag for this major tag.'
        if (
            not _minor_is_multiple(minor)
            and TagTicket.objects.filter(
                ticket_id=row.ticket_id,
                major_option=row.major_option,
                minor_option=minor,
            ).exclude(pk=row.pk).exists()
        ):
            return None, (
                f'Another tag on this ticket already uses "{minor.name}" under major "{row.major_option.name}".'
            )
        row.minor_option = minor
        row.minor_tag = minor.name

    if score_provided:
        try:
            row.score = parse_tag_score(score)
        except (TypeError, ValueError):
            return None, 'Score must be a valid number.'

    if comment_provided:
        row.comment = (comment or '').strip()

    row.save()
    return tag_ticket_to_dict(row), None


def _admin_ok(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    from .permissions import (
        can_manage_ticket_analysis_combo_options,
        can_manage_ticket_analysis_tagging_system,
        can_view_ticket_analysis_activity_users,
        is_ticket_analysis_new_admin,
    )
    return (
        is_ticket_analysis_new_admin(user)
        or can_manage_ticket_analysis_combo_options(user)
        or can_view_ticket_analysis_activity_users(user)
        or can_manage_ticket_analysis_tagging_system(user)
    )


def save_major_option(
    user,
    *,
    option_id=None,
    name='',
    sort_order=0,
    is_active=True,
    selection_mode=TagMajorOption.SELECTION_SINGLE,
):
    if not _admin_ok(user):
        return None, 'Admin permission required.'
    name = (name or '').strip()
    if not name:
        return None, 'Major tag name is required.'
    mode = (selection_mode or TagMajorOption.SELECTION_SINGLE).strip()
    if mode not in {TagMajorOption.SELECTION_SINGLE, TagMajorOption.SELECTION_MULTIPLE}:
        return None, 'Invalid selection mode.'
    if option_id:
        try:
            obj = TagMajorOption.objects.get(pk=int(option_id))
        except (TagMajorOption.DoesNotExist, TypeError, ValueError):
            return None, 'Major tag not found.'
        if TagMajorOption.objects.exclude(pk=obj.pk).filter(name__iexact=name).exists():
            return None, 'A major tag with this name already exists.'
        obj.name = name
        obj.sort_order = sort_order
        obj.is_active = is_active
        obj.selection_mode = mode
        obj.save()
        return {
            'id': obj.id,
            'name': obj.name,
            'sort_order': obj.sort_order,
            'is_active': obj.is_active,
            'selection_mode': obj.selection_mode,
        }, None
    if TagMajorOption.objects.filter(name__iexact=name).exists():
        return None, 'A major tag with this name already exists.'
    obj = TagMajorOption.objects.create(
        name=name,
        sort_order=sort_order,
        is_active=True,
        selection_mode=mode,
        created_by=user,
    )
    return {
        'id': obj.id,
        'name': obj.name,
        'sort_order': obj.sort_order,
        'is_active': obj.is_active,
        'selection_mode': obj.selection_mode,
    }, None


def delete_major_option(user, option_id):
    if not _admin_ok(user):
        return 'Admin permission required.'
    try:
        obj = TagMajorOption.objects.get(pk=int(option_id))
    except (TagMajorOption.DoesNotExist, TypeError, ValueError):
        return 'Major tag not found.'
    if TagTicket.objects.filter(major_option=obj).exists():
        obj.is_active = False
        obj.save(update_fields=['is_active'])
        return None
    obj.delete()
    return None


def _parse_work_group_ids(raw_ids):
    if raw_ids is None:
        return None
    if isinstance(raw_ids, str):
        raw_ids = [x.strip() for x in raw_ids.split(',') if x.strip()]
    result = []
    for item in raw_ids:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            continue
    return result


def save_minor_option(
    user,
    *,
    option_id=None,
    major_id=None,
    name='',
    sort_order=0,
    is_active=True,
    default_score=None,
    default_score_provided=False,
    work_group_ids=None,
    selection_mode=TagMinorOption.SELECTION_SINGLE,
):
    if not _admin_ok(user):
        return None, 'Admin permission required.'
    name = (name or '').strip()
    if not name:
        return None, 'Minor tag name is required.'
    mode = (selection_mode or TagMinorOption.SELECTION_SINGLE).strip()
    if mode not in {TagMinorOption.SELECTION_SINGLE, TagMinorOption.SELECTION_MULTIPLE}:
        return None, 'Invalid selection mode.'
    try:
        major = TagMajorOption.objects.get(pk=int(major_id), is_active=True)
    except (TagMajorOption.DoesNotExist, TypeError, ValueError):
        return None, 'Major tag not found.'

    parsed_default_score = None
    if default_score_provided:
        try:
            parsed_default_score = parse_tag_score(default_score)
        except (TypeError, ValueError):
            return None, 'Default score must be a valid number.'

    if option_id:
        try:
            obj = TagMinorOption.objects.get(pk=int(option_id), major=major)
        except (TagMinorOption.DoesNotExist, TypeError, ValueError):
            return None, 'Minor tag not found.'
        if TagMinorOption.objects.exclude(pk=obj.pk).filter(major=major, name__iexact=name).exists():
            return None, 'This minor tag already exists under the major tag.'
        obj.name = name
        obj.sort_order = sort_order
        obj.is_active = is_active
        obj.selection_mode = mode
        if default_score_provided:
            obj.default_score = parsed_default_score
        obj.save()
        if work_group_ids is not None:
            wg_qs = WorkGroup.objects.filter(pk__in=work_group_ids, is_active=True)
            obj.work_groups.set(wg_qs)
        obj = TagMinorOption.objects.prefetch_related('work_groups').get(pk=obj.pk)
        return _minor_to_dict(obj) | {'major_id': major.id, 'is_active': obj.is_active}, None

    if TagMinorOption.objects.filter(major=major, name__iexact=name).exists():
        return None, 'This minor tag already exists under the major tag.'
    obj = TagMinorOption.objects.create(
        major=major,
        name=name,
        sort_order=sort_order,
        is_active=True,
        selection_mode=mode,
        default_score=parsed_default_score if default_score_provided else None,
        created_by=user,
    )
    if work_group_ids is not None:
        wg_qs = WorkGroup.objects.filter(pk__in=work_group_ids, is_active=True)
        obj.work_groups.set(wg_qs)
    obj = TagMinorOption.objects.prefetch_related('work_groups').get(pk=obj.pk)
    return _minor_to_dict(obj) | {'major_id': major.id, 'is_active': obj.is_active}, None


def delete_minor_option(user, option_id):
    if not _admin_ok(user):
        return 'Admin permission required.'
    try:
        obj = TagMinorOption.objects.get(pk=int(option_id))
    except (TagMinorOption.DoesNotExist, TypeError, ValueError):
        return 'Minor tag not found.'
    if TagTicket.objects.filter(minor_option=obj).exists():
        obj.is_active = False
        obj.save(update_fields=['is_active'])
        return None
    obj.delete()
    return None
