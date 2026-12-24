"""Seed a whiteboard-like dynamic org tree for manage-departments testing.

  python manage.py seed_department_org_demo
  python manage.py seed_department_org_demo --replace
"""
from __future__ import annotations

import random

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from services.models import DepartmentNode

User = get_user_model()

FIRST = [
    'علی', 'رضا', 'محمد', 'حسین', 'سارا', 'مریم', 'نیما', 'آرش', 'الهام', 'نگار',
    'پارسا', 'کیان', 'مهسا', 'شایان', 'یاسمن', 'امیر', 'سپهر', 'نازنین',
]
LAST = [
    'محمدی', 'حسینی', 'رضایی', 'کریمی', 'موسوی', 'جعفری', 'نوری', 'صادقی',
    'کاظمی', 'احمدی', 'اکبری', 'مرادی', 'شریفی', 'طاهری',
]
BUILDINGS = [
    'برج آزادی', 'ساختمان مرکزی', 'دیتاسنتر غرب', 'پردیس فناوری',
    'ساختمان ICT', 'مرکز عملیات شبکه', 'برج تجارت',
]


def _person(rng: random.Random, prefix: str) -> dict:
    full = f'{rng.choice(FIRST)} {rng.choice(LAST)}'
    uname = f'{prefix}.{rng.randint(10, 99)}'.lower().replace(' ', '')
    mobile = f'09{rng.randint(10, 39)}{rng.randint(1000000, 9999999)}'
    return {
        'person_full_name': full,
        'manager_name': full,
        'person_username': uname[:150],
        'person_mobile': mobile,
        'building': rng.choice(BUILDINGS),
    }


class Command(BaseCommand):
    help = 'Seed demo org tree (MCI/Tel/CTIO/ICS/…) for manage-departments UI testing.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--replace',
            action='store_true',
            help='Delete ALL existing department_nodes before seeding.',
        )
        parser.add_argument('--seed', type=int, default=20261114)

    @transaction.atomic
    def handle(self, *args, **options):
        rng = random.Random(options['seed'])
        user = (
            User.objects.filter(is_superuser=True, is_active=True).order_by('id').first()
            or User.objects.filter(is_active=True).order_by('id').first()
        )
        if not user:
            self.stderr.write('No user found to set created_by.')
            return

        if options['replace']:
            deleted, _ = DepartmentNode.objects.all().delete()
            self.stdout.write(f'Cleared existing nodes (cascade rows≈{deleted}).')

        if DepartmentNode.objects.exists() and not options['replace']:
            self.stdout.write(self.style.WARNING(
                'department_nodes already has data. Re-run with --replace to rebuild demo tree.'
            ))
            return

        def make(name, *, code=None, parent=None, role=None, sort=0, prefix=None):
            p = _person(rng, prefix or (code or name)[:8])
            return DepartmentNode.objects.create(
                name=name,
                code=code,
                parent=parent,
                role=role,
                sort_order=sort,
                created_by=user,
                **p,
            )

        # Level 0
        mci = make('MCI', code='MCI', role=DepartmentNode.ROLE_SENIOR, sort=0, prefix='mci')
        ceo = make('CEO', code='CEO', role=DepartmentNode.ROLE_SENIOR, sort=1, prefix='ceo')

        # Level 1
        tel = make('Tel', code='TEL', parent=mci, role=DepartmentNode.ROLE_SENIOR, sort=0, prefix='tel')
        tech = make('Tech', code='TECH', parent=mci, role=DepartmentNode.ROLE_SENIOR, sort=1, prefix='tech')
        make('Office', code='CEO-OFF', parent=ceo, role=DepartmentNode.ROLE_MANAGER, sort=0, prefix='ceooff')

        # Level 2 under Tel
        ctio = make('CTIO', code='CTIO', parent=tel, role=DepartmentNode.ROLE_SENIOR, sort=0, prefix='ctio')
        make('CBO', code='CBO', parent=tel, role=DepartmentNode.ROLE_SENIOR, sort=1, prefix='cbo')
        make('CSO', code='CSO', parent=tel, role=DepartmentNode.ROLE_SENIOR, sort=2, prefix='cso')
        make('CFO', code='CFO', parent=tel, role=DepartmentNode.ROLE_SENIOR, sort=3, prefix='cfo')

        # Level 3 under CTIO
        ics = make('ICS', code='ICS', parent=ctio, role=DepartmentNode.ROLE_MANAGER, sort=0, prefix='ics')
        make('BSS', code='BSS', parent=ctio, role=DepartmentNode.ROLE_MANAGER, sort=1, prefix='bss')
        make('ESS', code='ESS', parent=ctio, role=DepartmentNode.ROLE_MANAGER, sort=2, prefix='ess')

        # Level 4 under ICS
        ism = make('ISM', code='ISM', parent=ics, role=DepartmentNode.ROLE_MANAGER, sort=0, prefix='ism')
        make('OSDB', code='OSDB', parent=ics, role=DepartmentNode.ROLE_MANAGER, sort=1, prefix='osdb')
        net = make('Net', code='NET', parent=ics, role=DepartmentNode.ROLE_MANAGER, sort=2, prefix='net')
        dc = make('DC', code='DC', parent=ics, role=DepartmentNode.ROLE_MANAGER, sort=3, prefix='dc')
        make('BH', code='BH', parent=ics, role=DepartmentNode.ROLE_MANAGER, sort=4, prefix='bh')
        make('IPBB', code='IPBB', parent=ics, role=DepartmentNode.ROLE_MANAGER, sort=5, prefix='ipbb')

        # Level 5
        bi = make('BI', code='BI', parent=ism, role=DepartmentNode.ROLE_MANAGER, sort=0, prefix='bi')
        sd = make('SD', code='SD', parent=ism, role=DepartmentNode.ROLE_MANAGER, sort=1, prefix='sd')
        make('Pr', code='PR', parent=ism, role=DepartmentNode.ROLE_MANAGER, sort=2, prefix='prj')

        # Level 6 — SD / BI / Net / DC experts
        for i, name in enumerate(['Analyze', 'Delivery', 'QA', 'Contact Center']):
            make(name, code=f'SD-{i+1}', parent=sd, role=DepartmentNode.ROLE_EXPERT, sort=i, prefix=f'sd{i}')
        for i, name in enumerate(['Static', 'Pass']):
            make(name, code=f'BI-{i+1}', parent=bi, role=DepartmentNode.ROLE_EXPERT, sort=i, prefix=f'bi{i}')
        for i, name in enumerate(['LAN', 'Data', 'Sec']):
            make(name, code=f'NET-{i+1}', parent=net, role=DepartmentNode.ROLE_EXPERT, sort=i, prefix=f'net{i}')
        for i, name in enumerate(['Linux', 'HW', 'Storage']):
            make(name, code=f'DC-{i+1}', parent=dc, role=DepartmentNode.ROLE_EXPERT, sort=i, prefix=f'dc{i}')

        # A few extra experts under Tech for density
        platform = make('Platform', code='PLAT', parent=tech, role=DepartmentNode.ROLE_MANAGER, sort=0, prefix='plat')
        for i, name in enumerate(['Cloud', 'DevOps', 'SRE']):
            make(name, code=f'PL-{i+1}', parent=platform, role=DepartmentNode.ROLE_EXPERT, sort=i, prefix=f'pl{i}')

        total = DepartmentNode.objects.count()
        self.stdout.write(self.style.SUCCESS(
            f'Seeded org demo tree: {total} nodes (MCI/CEO → Tel/Tech → CTIO → ICS → …).'
        ))
        self.stdout.write('Open: /app/services/manage-departments/')
