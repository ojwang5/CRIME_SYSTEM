"""Turn free-text narratives into a small, comparable modus-operandi vocabulary."""
from __future__ import annotations

from ai_engine.models import CaseMO, MOTag

RULES = [
    ('entry', 'unlocked_door', 'Unlocked door', ['unlocked', 'open door', 'left open']),
    ('entry', 'forced_door', 'Forced door', ['forced door', 'broke door', 'iron bar', 'break-in', 'broke in']),
    ('entry', 'roof_entry', 'Roof entry', ['roof entry', 'iron sheets', 'through the roof']),
    ('entry', 'window_entry', 'Window entry', ['window', 'louvre', 'grill']),
    ('approach', 'night_approach', 'Night approach', ['at night', 'night', 'midnight', 'dark']),
    ('approach', 'followed', 'Followed victim', ['followed', 'trailed', 'walking home']),
    ('approach', 'ambush', 'Ambush', ['ambush', 'blocked the road', 'waylaid']),
    ('disguise', 'face_mask', 'Face mask', ['mask', 'covered face', 'balaclava']),
    ('disguise', 'helmet', 'Helmet worn', ['helmet', 'hood']),
    ('vehicle', 'motorcycle', 'Motorcycle', ['motorcycle', 'boda', 'boda boda']),
    ('vehicle', 'motor_vehicle', 'Motor vehicle', ['vehicle', 'car', 'pickup', 'truck']),
    ('victim_type', 'residential', 'Residential', ['home', 'house', 'residence', 'homestead', 'rented room']),
    ('victim_type', 'commercial', 'Commercial', ['shop', 'stall', 'business', 'kiosk', 'office']),
    ('victim_type', 'public_transport', 'Public transport', ['bus', 'taxi', 'stage', 'passenger']),
    ('weapon_family', 'firearm', 'Firearm', ['gun', 'firearm', 'pistol', 'rifle', 'gunpoint']),
    ('weapon_family', 'blade', 'Blade', ['knife', 'blade', 'machete', 'panga']),
    ('weapon_family', 'blunt_object', 'Blunt object', ['blunt', 'club', 'bottle', 'iron bar', 'stick']),
]

TAG_INDEX = {(category, code): (name, keywords) for category, code, name, keywords in RULES}


def case_text(case) -> str:
    return ' '.join(filter(None, [
        case.narrative or '',
        case.suspect_description or '',
        case.offence.name if case.offence_id else '',
        case.weapon_type or '',
        case.village or '',
        case.parish or '',
    ])).lower()


def matched_codes(text: str) -> list[tuple[str, str, str]]:
    text = f' {text.lower()} '
    found = []
    for category, code, name, keywords in RULES:
        if any(keyword in text for keyword in keywords):
            found.append((category, code, name))
    return found


def tag_case(case) -> list[str]:
    text = case_text(case)
    names = []
    for category, code, name in matched_codes(text):
        tag, _ = MOTag.objects.get_or_create(
            category=category, code=code, defaults={'name': name},
        )
        CaseMO.objects.get_or_create(case=case, tag=tag)
        names.append(name)

    weapon_map = {'firearm': 'firearm', 'blade': 'blade', 'blunt': 'blunt_object'}
    code = weapon_map.get(case.weapon_type)
    if code:
        tag = MOTag.objects.filter(category='weapon_family', code=code).first()
        if tag:
            CaseMO.objects.get_or_create(case=case, tag=tag)
            if tag.name not in names:
                names.append(tag.name)
    return names


def _tag_index():
    """Return every rule/weapon tag, creating any that are missing."""
    index = {(tag.category, tag.code): tag for tag in MOTag.objects.all()}
    for category, code, name, keywords in RULES:
        if (category, code) not in index:
            tag, _ = MOTag.objects.get_or_create(
                category=category, code=code, defaults={'name': name},
            )
            index[(category, code)] = tag
    return index


def _tags_for_case(case, index) -> list[MOTag]:
    text = case_text(case)
    tags = [
        index[(category, code)]
        for category, code, name, keywords in RULES
        if any(keyword in text for keyword in keywords)
    ]
    weapon_map = {'firearm': 'firearm', 'blade': 'blade', 'blunt': 'blunt_object'}
    weapon_code = weapon_map.get(case.weapon_type)
    if weapon_code and ('weapon_family', weapon_code) in index:
        tags.append(index[('weapon_family', weapon_code)])
    unique = {}
    for tag in tags:
        unique[tag.pk] = tag
    return list(unique.values())


def tag_cases(cases) -> int:
    """Tag a batch of cases with a bounded number of database queries."""
    cases = list(cases)
    if not cases:
        return 0

    index = _tag_index()
    case_ids = [case.pk for case in cases]
    existing = set()
    for offset in range(0, len(case_ids), 500):
        existing.update(
            CaseMO.objects.filter(case_id__in=case_ids[offset:offset + 500])
            .values_list('case_id', 'tag_id')
        )

    objects = []
    for case in cases:
        for tag in _tags_for_case(case, index):
            if (case.pk, tag.pk) in existing:
                continue
            objects.append(CaseMO(case_id=case.pk, tag_id=tag.pk))

    if objects:
        CaseMO.objects.bulk_create(objects, batch_size=400, ignore_conflicts=True)
    return len(cases)


def case_mo_names(case) -> list[str]:
    cached = getattr(case, '_prefetched_objects_cache', None)
    if cached and 'mo_tags' in cached:
        return [item.tag.name for item in cached['mo_tags']]
    return list(case.mo_tags.select_related('tag').values_list('tag__name', flat=True))
