import csv
import hashlib
import io
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from .models import (
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewRawRow,
    TicketAnalysisNewWorkflowEvent,
)
from .ticket_analysis_new_import import import_csv_bundle
from .ticket_analysis_new_sdm import fetch_all_status_tickets, fetch_pickup_queue_tickets
from .ticket_analysis_new_sftp import (
    EXPECTED_CSV_FILES,
    _fingerprint_matches,
    summarize_csv_stream,
)
from .ticket_analysis_new_source import get_or_create_ta_new_config
from .ticket_analysis_new_workflow import _fetch_process_records


class _FakeHostKey:
    def __init__(self, value=b'test-host-key'):
        self.value = value

    def asbytes(self):
        return self.value

    def get_fingerprint(self):
        return hashlib.md5(self.value).digest()


class TicketAnalysisNewCsvPreviewTests(SimpleTestCase):
    def test_preview_returns_first_last_and_exact_total(self):
        content = 'id,name\n' + '\n'.join(f'{index},row-{index}' for index in range(1, 26))
        result = summarize_csv_stream(io.StringIO(content), filename='sample.csv', limit=10)
        self.assertEqual(result['total_rows'], 25)
        self.assertEqual(result['first_rows'][0], ['1', 'row-1'])
        self.assertEqual(result['first_rows'][-1], ['10', 'row-10'])
        self.assertEqual(result['last_rows'][0], ['16', 'row-16'])
        self.assertEqual(result['last_rows'][-1], ['25', 'row-25'])


class TicketAnalysisNewSftpImportTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.source = Path(self.temp.name)
        self.config = get_or_create_ta_new_config()
        self._write_bundle()

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, name, headers, rows=()):
        with (self.source / name).open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=headers)
            writer.writeheader()
            writer.writerows(rows)

    def _write_bundle(self):
        self._write('TBL_UM_USER.csv', ['PROCESSID', 'USER_ID', 'USERNAME', 'FULLNAME'], [
            {'PROCESSID': 'up1', 'USER_ID': 'u1', 'USERNAME': 'alice', 'FULLNAME': 'Alice Admin'},
        ])
        self._write('TBL_UM_GROUP.csv', ['PROCESSID', 'GROUP_ID', 'GROUP_NAME', 'FULLNAME'], [
            {'PROCESSID': 'gp1', 'GROUP_ID': 'g1', 'GROUP_NAME': 'ICS-SM-REQUESTANALYZE', 'FULLNAME': ''},
        ])
        self._write(
            'NF_SYS_PROCESS.csv',
            [
                'PROCESSID', 'ORDERID', 'TITLE', 'CREATORID', 'CREATETIME', 'ENDTIME',
                'PROCESSSTATUS', 'LASTUPDATETIME', 'PARTICIPANT',
            ],
            [{
                'PROCESSID': 'p1',
                'ORDERID': 'MCI-NR-20260928-00001',
                'TITLE': 'Fixture ticket',
                'CREATORID': 'u1',
                'CREATETIME': '2026-09-28 10:00:00',
                'ENDTIME': '',
                'PROCESSSTATUS': 'running',
                'LASTUPDATETIME': '2026-09-28 11:00:00',
                'PARTICIPANT': 'group:g1;',
            }],
        )
        type_headers = [
            'PROCESSID', 'ORDERID', 'CUSTOMORDERID', 'PROCESSSTATUS', 'NEXTPRINCIPAL',
            'CREATE_DATE',
        ]
        self._write('TBL_WFNR_DATASOURCE.csv', type_headers + [
            'CNRTITLE_', 'CNRPROJECTNAME_', 'CNRREQUESTACCESS_', 'MANAGER_USER_5086830',
        ], [{
            'PROCESSID': 'p1',
            'ORDERID': 'MCI-NR-20260928-00001',
            'CUSTOMORDERID': 'MCI-NR-20260928-00001',
            'PROCESSSTATUS': 'running',
            'NEXTPRINCIPAL': 'group:g1;',
            'CREATE_DATE': '2026-09-28 11:00:00',
            'CNRTITLE_': 'Fixture ticket',
            'CNRPROJECTNAME_': 'Project Alpha',
            'CNRREQUESTACCESS_': 'Network Access',
            'MANAGER_USER_5086830': 'u1',
        }])
        for name in (
            'TBL_WFVMR_DATASOURCE.csv', 'TBL_WFPMR_DATASOURCE.csv',
            'TBL_WFPSR_DATASOURCE.csv', 'TBL_WFOSR_DATASOURCE.csv',
            'TBL_WFOPS_DATASOURCE.csv',
        ):
            self._write(name, type_headers)
        self._write(
            'NF_SYS_PROCESS_RECORD.csv',
            [
                'ID', 'PROCESSID', 'PERFORMMETHOD', 'OPERATETIME', 'OPERATORID',
                'OPERATORNAME', 'WORKITEMID', 'WORKITEMNAME', 'NEXTSTEP', 'ASSIGNTO',
                'MEMO', 'STEPID', 'BUSINESSSTATUS', 'TRANSITIONID', 'INACTIVE', 'JUMPED',
            ],
            [
                {
                    'ID': 'r0', 'PROCESSID': 'p1', 'PERFORMMETHOD': 'Create',
                    'OPERATETIME': '2026-09-28 10:05:00', 'OPERATORID': 'u1',
                    'OPERATORNAME': 'Alice Admin', 'WORKITEMID': 'w0',
                    'WORKITEMNAME': 'Create NR', 'NEXTSTEP': 'Manager Approve',
                    'ASSIGNTO': 'user:u1;', 'MEMO': 'Created', 'STEPID': 's0',
                    'BUSINESSSTATUS': 'Created', 'TRANSITIONID': 't0',
                    'INACTIVE': '0', 'JUMPED': '0',
                },
                {
                    'ID': 'r1', 'PROCESSID': 'p1', 'PERFORMMETHOD': 'Accept',
                    'OPERATETIME': '2026-09-28 10:30:00', 'OPERATORID': 'u1',
                    'OPERATORNAME': 'Alice Admin', 'WORKITEMID': 'w1',
                    'WORKITEMNAME': 'Manager Approve', 'NEXTSTEP': 'Request Analyze',
                    'ASSIGNTO': 'group:g1;', 'MEMO': 'Approved', 'STEPID': 's1',
                    'BUSINESSSTATUS': 'Accepted', 'TRANSITIONID': 't1',
                    'INACTIVE': '0', 'JUMPED': '0',
                },
            ],
        )
        self._write(
            'TBL_DATASTORE.csv',
            ['ID', 'PROCESSID', 'WORKITEMINDEX', 'FORMID', 'FIELDID', 'BUSINESSMODELID',
             'STRINGVALUE', 'NUMBERVALUE', 'DATEVALUE', 'FIELDTYPE', 'CREATE_DATE'],
        )
        self._write(
            'TBL_FORMCONF_OPTIONS.csv',
            ['ID', 'DATASOURCEID', 'OPTIONLABEL', 'ORDERNUMBER', 'EMBEDHELP',
             'CONDITION', 'STATE', 'RELATEDVALUE', 'DATASTOREID'],
            [{
                'ID': '93368020',
                'DATASOURCEID': '1018930',
                'OPTIONLABEL': 'TOP IN',
                'ORDERNUMBER': '1',
                'EMBEDHELP': '',
                'CONDITION': '',
                'STATE': '1',
                'RELATEDVALUE': '',
                'DATASTOREID': '',
            }],
        )
        self._write('TBL_WF_TABLECOMPONENT_INFO.csv', ['ID', 'DATASTORE_ID', 'VALUE'])
        self.assertEqual(set(EXPECTED_CSV_FILES), {item.name for item in self.source.iterdir()})

    def test_full_import_publishes_ticket_workflow_and_raw_rows(self):
        result = import_csv_bundle(self.config, local_source_dir=self.source, full_sync=True)

        self.config.refresh_from_db()
        self.assertEqual(result['tickets'], 1)
        self.assertEqual(self.config.active_batch_id, result['batch_id'])
        ticket = TicketAnalysisNewImportedTicket.objects.get(batch_id=result['batch_id'])
        self.assertEqual(ticket.creator, 'Alice Admin')
        self.assertEqual(ticket.project_name, 'Project Alpha')
        self.assertEqual(ticket.request_type, 'Network Access')
        self.assertTrue(ticket.queue_eligible)
        self.assertEqual(
            TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=result['batch_id']).count(),
            2,
        )
        self.assertGreater(
            TicketAnalysisNewRawRow.objects.filter(batch_id=result['batch_id']).count(),
            0,
        )

        queue = fetch_pickup_queue_tickets(user=None)
        self.assertEqual(queue['rows'][0]['ticket_id'], ticket.ticket_id)
        catalog = fetch_all_status_tickets()
        self.assertEqual(catalog['rows'][0]['request_type'], 'Network Access')
        records = _fetch_process_records('sftp', ticket.ticket_id, process_id='p1')
        self.assertEqual(records[0]['phase'], 'Manager Approve')

    def test_project_list_option_id_resolves_to_label(self):
        with (self.source / 'TBL_WFNR_DATASOURCE.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(
                stream,
                fieldnames=[
                    'PROCESSID', 'ORDERID', 'CUSTOMORDERID', 'PROCESSSTATUS', 'NEXTPRINCIPAL',
                    'CREATE_DATE', 'CNRTITLE_', 'CNRPROJECTNAME_', 'CNRPROJECTLIST_',
                    'CNRPROJECTCUSTOM_', 'CNRREQUESTACCESS_', 'MANAGER_USER_5086830',
                ],
            )
            writer.writeheader()
            writer.writerow({
                'PROCESSID': 'p1',
                'ORDERID': 'MCI-NR-20260928-00001',
                'CUSTOMORDERID': 'MCI-NR-20260928-00001',
                'PROCESSSTATUS': 'running',
                'NEXTPRINCIPAL': 'group:g1;',
                'CREATE_DATE': '2026-09-28 11:00:00',
                'CNRTITLE_': 'Fixture ticket',
                'CNRPROJECTNAME_': '',
                'CNRPROJECTLIST_': '93368020',
                'CNRPROJECTCUSTOM_': '',
                'CNRREQUESTACCESS_': 'Network Access',
                'MANAGER_USER_5086830': 'u1',
            })
        result = import_csv_bundle(self.config, local_source_dir=self.source, full_sync=True)
        ticket = TicketAnalysisNewImportedTicket.objects.get(batch_id=result['batch_id'])
        self.assertEqual(ticket.project_name, 'TOP IN')

    def test_later_empty_wf_row_does_not_wipe_project_or_manager(self):
        with (self.source / 'TBL_WFNR_DATASOURCE.csv').open('a', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(
                stream,
                fieldnames=[
                    'PROCESSID', 'ORDERID', 'CUSTOMORDERID', 'PROCESSSTATUS', 'NEXTPRINCIPAL',
                    'CREATE_DATE', 'CNRTITLE_', 'CNRPROJECTNAME_', 'CNRREQUESTACCESS_',
                    'MANAGER_USER_5086830',
                ],
            )
            writer.writerow({
                'PROCESSID': 'p1',
                'ORDERID': 'MCI-NR-20260928-00001',
                'CUSTOMORDERID': 'MCI-NR-20260928-00001',
                'PROCESSSTATUS': 'running',
                'NEXTPRINCIPAL': '',
                'CREATE_DATE': '2026-09-28 12:00:00',
                'CNRTITLE_': '',
                'CNRPROJECTNAME_': '',
                'CNRREQUESTACCESS_': '',
                'MANAGER_USER_5086830': '',
            })
        result = import_csv_bundle(self.config, local_source_dir=self.source, full_sync=True)
        ticket = TicketAnalysisNewImportedTicket.objects.get(batch_id=result['batch_id'])
        self.assertEqual(ticket.project_name, 'Project Alpha')
        self.assertEqual(ticket.manager, 'Alice Admin')

    def test_failed_batch_does_not_replace_active_batch(self):
        first = import_csv_bundle(self.config, local_source_dir=self.source, full_sync=True)
        self._write('NF_SYS_PROCESS.csv', ['BROKEN'], [{'BROKEN': 'value'}])
        with self.assertRaises(ValueError):
            import_csv_bundle(self.config, local_source_dir=self.source, full_sync=True)
        self.config.refresh_from_db()
        self.assertEqual(self.config.active_batch_id, first['batch_id'])

    def test_management_page_requires_staff(self):
        user = User.objects.create_user('staff', password='pw', is_staff=True)
        self.client.force_login(user)
        response = self.client.get('/management/ticket-analysis-new-sftp/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ticket Analysis New — SFTP')

    def test_host_key_fingerprint_accepts_sha256_and_md5(self):
        key = _FakeHostKey()
        sha = 'SHA256:' + __import__('base64').b64encode(
            hashlib.sha256(key.asbytes()).digest()
        ).decode().rstrip('=')
        md5 = ':'.join(f'{part:02x}' for part in key.get_fingerprint())
        self.assertTrue(_fingerprint_matches(sha, key))
        self.assertTrue(_fingerprint_matches(f'MD5:{md5}', key))
        self.assertFalse(_fingerprint_matches('SHA256:not-the-key', key))

    def test_suggest_execute_matches_imported_ticket(self):
        from .ticket_analysis_new_view_engine import execute_view_definition
        from .ticket_analysis_new_view_suggest import suggest_view_definition

        self._write_bundle()
        result = import_csv_bundle(self.config, local_source_dir=self.source, full_sync=True)
        batch_id = result['batch_id']
        suggested = suggest_view_definition(
            wanted=['ticket_id', 'title', 'creator', 'manager', 'project_name', 'request_type'],
            batch_id=batch_id,
        )
        executed = execute_view_definition(
            suggested['definition'],
            batch_id=batch_id,
            limit=10,
            include_all_merged_fields=False,
        )
        self.assertGreaterEqual(executed['total'], 1)
        row = executed['rows'][0]
        self.assertEqual(row.get('ticket_id'), 'MCI-NR-20260928-00001')
        self.assertEqual(row.get('creator'), 'Alice Admin')
        self.assertEqual(row.get('manager'), 'Alice Admin')
        self.assertEqual(row.get('project_name'), 'Project Alpha')
        self.assertEqual(row.get('request_type'), 'Network Access')


class TicketAnalysisNewViewEngineTests(SimpleTestCase):
    def test_normalize_source_name(self):
        from .ticket_analysis_new_view_engine import normalize_source_name, source_display_name

        self.assertEqual(normalize_source_name('NF_SYS_PROCESS.csv'), 'NF_SYS_PROCESS')
        self.assertEqual(source_display_name('NF_SYS_PROCESS'), 'NF_SYS_PROCESS.csv')

    def test_view_builder_permission_staff_only_by_default(self):
        from django.contrib.auth.models import User
        from .permissions import can_manage_tan_sftp_data_views

        user = User(username='u1', is_staff=False, is_superuser=False)
        self.assertFalse(can_manage_tan_sftp_data_views(user))
        staff = User(username='s1', is_staff=True)
        self.assertTrue(can_manage_tan_sftp_data_views(staff))

    def test_preview_all_fields_includes_joined_columns(self):
        from .ticket_analysis_new_view_engine import _all_fields_row

        row = _all_fields_row(
            {'ORDERID': 'T1', 'TITLE': 'Hello'},
            [('TBL_DATASTORE', {'PROCESSID': 'P1', 'FIELDID': '99'})],
        )
        self.assertEqual(row['ORDERID'], 'T1')
        self.assertEqual(row['TBL_DATASTORE.FIELDID'], '99')

    def test_import_stages_duplicate_natural_keys_once(self):
        from .ticket_analysis_new_import import _stage_raw_row

        store: dict = {}
        row_a = {'PROCESSID': 'p1', 'ORDERID': 'MCI-NR-1', 'TITLE': 'First'}
        row_b = {'PROCESSID': 'p1', 'ORDERID': 'MCI-NR-1', 'TITLE': 'Updated'}
        _stage_raw_row(store, batch_id='b1', source_name='NF_SYS_PROCESS.csv', row_number=2, row=row_a)
        _stage_raw_row(store, batch_id='b1', source_name='NF_SYS_PROCESS.csv', row_number=99, row=row_b)
        self.assertEqual(len(store), 1)
        stored = store[next(iter(store))]
        self.assertEqual(stored.row_number, 99)
        self.assertEqual(stored.payload.get('TITLE'), 'Updated')

    def test_process_scoped_user_and_group_natural_keys(self):
        from .ticket_analysis_new_import import _natural_key

        self.assertNotEqual(
            _natural_key(
                'TBL_UM_USER.csv',
                {'PROCESSID': 'p1', 'USER_ID': '7'},
                2,
            ),
            _natural_key(
                'TBL_UM_USER.csv',
                {'PROCESSID': 'p2', 'USER_ID': '7'},
                3,
            ),
        )
        self.assertNotEqual(
            _natural_key(
                'TBL_UM_GROUP.csv',
                {'PROCESSID': 'p1', 'GROUP_ID': '9'},
                2,
            ),
            _natural_key(
                'TBL_UM_GROUP.csv',
                {'PROCESSID': 'p2', 'GROUP_ID': '9'},
                3,
            ),
        )

    def test_datastore_natural_key_ignores_broken_export_id(self):
        from .ticket_analysis_new_import import _natural_key

        base = {
            'ID': '5.68387E+15',
            'PROCESSID': 'p1',
            'WORKITEMINDEX': '2',
            'FORMID': 'f1',
            'FIELDID': 'field1',
            'STRINGVALUE': 'value',
        }
        changed_id = dict(base, ID='5.68388E+15')
        changed_value = dict(base, STRINGVALUE='other')
        self.assertEqual(
            _natural_key('TBL_DATASTORE.csv', base, 2),
            _natural_key('TBL_DATASTORE.csv', changed_id, 99),
        )
        self.assertNotEqual(
            _natural_key('TBL_DATASTORE.csv', base, 2),
            _natural_key('TBL_DATASTORE.csv', changed_value, 2),
        )

    def test_dynamic_unknown_csv_uses_stable_content_key(self):
        from .ticket_analysis_new_import import _natural_key

        row = {'LOOKUP_CODE': 'A', 'LABEL': 'Alpha'}
        self.assertEqual(
            _natural_key('TBL_NEW_LOOKUP.csv', row, 2),
            _natural_key('TBL_NEW_LOOKUP.csv', row, 900),
        )

    def test_normalize_csv_column_name_strips_bom(self):
        from .ticket_analysis_new_encoding import normalize_csv_column_name, payload_get

        self.assertEqual(normalize_csv_column_name('\ufeffPROCESSID'), 'PROCESSID')
        self.assertEqual(normalize_csv_column_name('ï»¿PROCESSID'), 'PROCESSID')
        payload = {'ï»¿PROCESSID': 'p-1', 'TITLE': 'x'}
        self.assertEqual(payload_get(payload, 'PROCESSID'), 'p-1')

    def test_fix_mojibake_utf8_persian(self):
        from .ticket_analysis_new_encoding import fix_mojibake, normalize_display_text

        raw = b'\xd8\xa7\xd8\xb1\xd8\xa7\xd8\xa6\xd9\x87'
        original = raw.decode('utf-8')
        garbled = raw.decode('latin-1')
        self.assertNotEqual(garbled, original)
        self.assertEqual(fix_mojibake(garbled), original)
        self.assertEqual(normalize_display_text(garbled), original)

    def test_decode_csv_bytes_cp1256(self):
        from .ticket_analysis_new_encoding import decode_csv_bytes

        raw = 'سلام,123\n'.encode('cp1256')
        decoded, enc = decode_csv_bytes(raw)
        self.assertIn('1256', enc.lower())
        self.assertIn('سلام', decoded)

    def test_strict_utf8_rejects_non_utf8(self):
        from .ticket_analysis_new_encoding import SftpCsvEncodingError, decode_csv_bytes_strict_utf8

        raw = 'سلام'.encode('cp1256')
        with self.assertRaises(SftpCsvEncodingError):
            decode_csv_bytes_strict_utf8(raw, label='test.csv')

    def test_strict_utf8_accepts_bom_and_persian(self):
        from .ticket_analysis_new_encoding import decode_csv_bytes_strict_utf8

        raw = '\ufeffTITLE,ORDERID\nتست,MCI-NR-1\n'.encode('utf-8')
        text, enc = decode_csv_bytes_strict_utf8(raw, label='NF_SYS_PROCESS.csv')
        self.assertEqual(enc, 'utf-8')
        self.assertIn('تست', text)

    def test_validate_join_definitions_requires_keys(self):
        from .ticket_analysis_new_view_engine import validate_join_definitions

        with self.assertRaises(ValueError):
            validate_join_definitions(
                [{'source': 'TBL_UM_USER.csv', 'left_key': 'PROCESSID', 'right_key': ''}],
                require_at_least_one=True,
            )

    def test_join_view_column_catalog_prefixes_joined_table(self):
        from unittest.mock import patch

        from .ticket_analysis_new_view_engine import join_view_column_catalog

        schema = {
            'batch_id': 'test',
            'sources': {
                'NF_SYS_PROCESS.csv': ['ORDERID', 'TITLE'],
                'TBL_UM_USER.csv': ['USER_ID', 'USERNAME'],
            },
        }
        definition = {
            'base_source': 'NF_SYS_PROCESS.csv',
            'joins': [{
                'source': 'TBL_UM_USER.csv',
                'left_key': 'CREATORID',
                'right_key': 'USER_ID',
                'join_type': 'left',
            }],
            'projections': [],
        }
        with patch('services.ticket_analysis_new_view_engine.get_batch_schema', return_value=schema):
            catalog = join_view_column_catalog(definition, require_join=True)
        ids = {item['id'] for item in catalog}
        self.assertIn('ORDERID', ids)
        self.assertIn('TBL_UM_USER.USERNAME', ids)

    def test_join_column_prefixes_duplicate_same_table(self):
        from .ticket_analysis_new_view_engine import join_column_prefixes

        joins = [
            {'source': 'TBL_UM_USER.csv', 'left_key': 'A', 'right_key': 'USER_ID'},
            {'source': 'TBL_UM_USER.csv', 'left_key': 'B', 'right_key': 'USER_ID'},
        ]
        self.assertEqual(join_column_prefixes(joins), ['TBL_UM_USER__1', 'TBL_UM_USER__2'])

    def test_view_filters_ticket_type_and_request(self):
        from .ticket_analysis_new_view_filters import row_passes_view_filters

        defn = {
            'joins': [{
                'source': 'TBL_WFVMR_DATASOURCE.csv',
                'left_key': 'PROCESSID',
                'right_key': 'PROCESSID',
            }],
        }
        join_tags = ['TBL_WFVMR_DATASOURCE']
        merged = {'ORDERID': 'MCI-VMR-20260530-00007', 'CVMREQUESTTYPE_': '61585860'}
        joined_row = {
            'ORDERID': 'MCI-VMR-20260530-00007',
            'TBL_WFVMR_DATASOURCE.CVMREQUESTTYPE_': '61585860',
        }
        filters = {
            'ticket_types': ['VMR'],
            'request_by_type': {'VMR': ['61585860']},
        }
        self.assertTrue(
            row_passes_view_filters(
                defn=defn,
                join_tags=join_tags,
                joined_row=joined_row,
                merged=merged,
                batch_id='',
                filters=filters,
            ),
        )
        filters['request_by_type'] = {'VMR': ['61585850']}
        self.assertFalse(
            row_passes_view_filters(
                defn=defn,
                join_tags=join_tags,
                joined_row=joined_row,
                merged=merged,
                batch_id='',
                filters=filters,
            ),
        )

    def test_coalesce_project_resolves_option_id(self):
        from unittest.mock import patch

        from .ticket_analysis_new_view_engine import _coalesce_project_from_joins

        defn = {
            'joins': [{
                'source': 'TBL_WFNR_DATASOURCE.csv',
                'left_key': 'PROCESSID',
                'right_key': 'PROCESSID',
            }],
        }
        join_tags = ['TBL_WFNR_DATASOURCE']
        joined_row = {
            'ORDERID': 'T1',
            'TITLE': 'T',
            'TBL_WFNR_DATASOURCE.CNRPROJECTNAME_': '',
            'TBL_WFNR_DATASOURCE.CNRPROJECTLIST_': '93368020',
        }
        merged = {'TITLE': 'T'}
        options = {'93368020': 'TOP IN'}
        with patch(
            'services.ticket_analysis_new_view_engine.get_form_option_labels',
            return_value=options,
        ):
            val = _coalesce_project_from_joins(defn, join_tags, joined_row, merged, batch_id='b1')
        self.assertEqual(val, 'TOP IN')

    def test_suggest_view_definition_maps_creator_and_manager(self):
        from unittest.mock import patch

        from .ticket_analysis_new_view_suggest import suggest_view_definition

        schema = {
            'batch_id': 'b1',
            'sources': {
                'NF_SYS_PROCESS.csv': ['ORDERID', 'TITLE', 'CREATORID', 'PROCESSID'],
                'TBL_UM_USER.csv': ['USER_ID', 'USERNAME', 'FULLNAME'],
                'TBL_WFNR_DATASOURCE.csv': [
                    'PROCESSID', 'MANAGER_USER_5086830', 'CNRPROJECTNAME_', 'CNRREQUESTACCESS_',
                ],
            },
        }
        with patch('services.ticket_analysis_new_view_suggest.get_batch_schema', return_value=schema):
            result = suggest_view_definition(
                wanted=['ticket_id', 'creator', 'manager', 'project_name'],
                batch_id='b1',
            )
        cols = {p['key']: p['column'] for p in result['definition']['projections']}
        self.assertEqual(cols.get('ticket_id'), 'ORDERID')
        self.assertTrue(cols.get('creator', '').endswith('.FULLNAME') or cols.get('creator', '').endswith('.USERNAME'))
        self.assertEqual(cols.get('manager'), 'TBL_WFNR_DATASOURCE.ORDERID')
        join_sources = [j['source'] for j in result['definition']['joins']]
        self.assertEqual(join_sources.count('TBL_UM_USER.csv'), 1)
        self.assertNotIn('MANAGER_USER_5086830', [j.get('left_key') for j in result['definition']['joins']])
        self.assertTrue(
            cols.get('project_name', '').endswith('CNRPROJECTNAME_')
            or cols.get('project_name', '').endswith('ORDERID'),
        )


class TicketAnalysisNewWorkflowFilterTests(SimpleTestCase):
    def test_normalize_status_buckets_defaults_to_all(self):
        from .ticket_analysis_new_sdm import _normalize_status_buckets

        self.assertEqual(
            _normalize_status_buckets(None),
            ['Running', 'Completed', 'Aborted'],
        )
        self.assertEqual(_normalize_status_buckets(['running', 'Completed']), ['Running', 'Completed'])


class TicketAnalysisNewQaWorkflowTests(SimpleTestCase):
    def test_pmr_perform_method_mapping(self):
        from .ticket_analysis_new_qa_workflow import (
            classify_pmr_perform_method,
            ticket_passes_qa_workflow_gate,
        )

        self.assertEqual(classify_pmr_perform_method('Accept to User Conf'), 'User Confirmation')
        self.assertEqual(classify_pmr_perform_method('to Process Ten'), 'Process Ten PMR')
        events = {'p1': [{'PERFORMMETHOD': 'to Process Ten'}]}
        ok, label = ticket_passes_qa_workflow_gate(
            ticket_type='PMR',
            source_table='TBL_WFPMR_DATASOURCE',
            process_id='p1',
            events_by_process=events,
        )
        self.assertTrue(ok)
        self.assertIn('Process Ten', label)


class TicketAnalysisNewQaClassificationTests(SimpleTestCase):
    def test_classify_nr_network_access(self):
        from .ticket_analysis_new_qa_classification import classify_type_of_request

        label = classify_type_of_request('NR', 'Network Access from Server to Server')
        self.assertIn('Server To Server', label)

    def test_ticket_type_from_datasource_table(self):
        from .ticket_analysis_new_qa_classification import ticket_type_from_source

        self.assertEqual(ticket_type_from_source(source_table='TBL_WFPSR_DATASOURCE'), 'PSR')
        self.assertEqual(ticket_type_from_source(source_table='TBL_WFZBX_DATASOURCE'), 'ZBX')
        self.assertEqual(ticket_type_from_source(ticket_id='MCI-NR-20260101-00001'), 'NR')

    def test_datasource_registry_discovers_zbx_csv(self):
        from .ticket_analysis_new_datasource_registry import (
            discover_wf_datasource_csvs,
            effective_source_order,
            ticket_type_from_datasource_csv,
        )

        names = ['TBL_WFVMR_DATASOURCE.csv', 'TBL_WFZBX_DATASOURCE.csv', 'NF_SYS_PROCESS.csv']
        self.assertIn('TBL_WFZBX_DATASOURCE.csv', discover_wf_datasource_csvs(names))
        self.assertEqual(ticket_type_from_datasource_csv('TBL_WFZBX_DATASOURCE.csv'), 'ZBX')
        order = effective_source_order(names)
        self.assertIn('TBL_WFZBX_DATASOURCE.csv', order)


class TicketAnalysisNewWorkflowRoleTests(SimpleTestCase):
    def test_creator_manager_from_operate_time_order(self):
        from .ticket_analysis_new_workflow_roles import creator_manager_create_time

        events = [
            {'ID': '2', 'OPERATETIME': '2026-10-06 08:57:12', 'OPERATORNAME': 'Manager Person'},
            {'ID': '1', 'OPERATETIME': '2026-10-05 16:47:08', 'OPERATORNAME': 'Creator Person'},
        ]
        creator, manager, created = creator_manager_create_time(events)
        self.assertEqual(creator, 'Creator Person')
        self.assertEqual(manager, 'Manager Person')
        self.assertEqual(created.strftime('%Y-%m-%d %H:%M:%S'), '2026-10-05 16:47:08')


class TicketAnalysisNewCombinedSqlTests(SimpleTestCase):
    def test_sql_builders_include_union_and_views(self):
        from .ticket_analysis_new_combined_sql import (
            build_vw_tan_all_tickets_queue_sql,
            build_vw_tan_ticket_workflow_sql,
        )

        all_sql = build_vw_tan_ticket_workflow_sql()
        self.assertIn('active_batch', all_sql)
        self.assertIn('TicketId', all_sql)
        self.assertIn('ticket_analysis_new_imported_ticket', all_sql)
        queue_sql = build_vw_tan_all_tickets_queue_sql()
        self.assertIn('ics-sm-requestanalyze', queue_sql.lower())
        self.assertIn('ticket_analysis_new_pickup', queue_sql)

    def test_ticket_analysis_steps_views_columns_and_type_filter(self):
        from unittest.mock import patch

        from .ticket_analysis_new_type_views import (
            all_type_view_definitions,
            build_vw_tan_ticket_analysis_steps_sql,
        )

        def _fake_table(source_csv: str) -> str:
            return source_csv.removesuffix('.csv')

        with patch(
            'services.ticket_analysis_new_combined_sql.resolve_storage_table',
            side_effect=_fake_table,
        ):
            all_steps = build_vw_tan_ticket_analysis_steps_sql()
            vmr = build_vw_tan_ticket_analysis_steps_sql(ticket_type='VMR')
        self.assertIn('[Ticket ID]', all_steps)
        self.assertIn('[Running Activity]', all_steps)
        self.assertIn('[Last Step Flag]', all_steps)
        self.assertIn('[Step Age]', all_steps)
        self.assertIn("t.[ticket_type]))) = N'VMR'", vmr)
        names = {row[2] for row in all_type_view_definitions()}
        self.assertIn('VW_TAN_VMR_TICKET_ANALYSIS', names)
        self.assertIn('VW_TAN_PMR_TICKET_ANALYSIS', names)
        self.assertIn('VW_TAN_TICKET_ANALYSIS_STEPS', names)


class RelationalTableNameTests(SimpleTestCase):
    def test_canonical_csv_avoids_tan_sftp_process_csv_suffix(self):
        from .ticket_analysis_new_relational import (
            canonical_source_csv,
            source_table_name,
        )

        self.assertEqual(canonical_source_csv('NF_SYS_PROCESS.csv'), 'NF_SYS_PROCESS.csv')
        self.assertEqual(canonical_source_csv('NF_SYS_PROCESS.CSV'), 'NF_SYS_PROCESS.csv')
        self.assertEqual(canonical_source_csv('NF_SYS_PROCESS.csv.csv'), 'NF_SYS_PROCESS.csv')
        self.assertEqual(canonical_source_csv('NF_SYS_PROCESS_utf8.csv'), 'NF_SYS_PROCESS.csv')
        self.assertEqual(canonical_source_csv('NF_SYS_PROCESS_RECORD_utf8.CSV'), 'NF_SYS_PROCESS_RECORD.csv')
        self.assertEqual(source_table_name('NF_SYS_PROCESS.csv.csv'), 'tan_sftp_NF_SYS_PROCESS')
        self.assertEqual(source_table_name('NF_SYS_PROCESS_utf8.csv'), 'tan_sftp_NF_SYS_PROCESS')

    def test_sftp_files_to_download_skips_utf8_encoding_variants(self):
        from .ticket_analysis_new_datasource_registry import (
            is_encoding_variant_csv,
            sftp_files_to_download,
        )
        from .ticket_analysis_new_sftp import EXPECTED_CSV_FILES

        self.assertTrue(is_encoding_variant_csv('NF_SYS_PROCESS_RECORD_utf8.csv'))
        self.assertTrue(is_encoding_variant_csv('TBL_WFOPS_DATASOURCE_utf-8.CSV'))
        self.assertFalse(is_encoding_variant_csv('NF_SYS_PROCESS_RECORD.csv'))

        remote = set(EXPECTED_CSV_FILES) | {
            'NF_SYS_PROCESS_RECORD_utf8.csv',
            'TBL_WFZBX_DATASOURCE_utf8.csv',
            'TBL_WFZBX_DATASOURCE.csv',
        }
        names = sftp_files_to_download(remote)
        self.assertNotIn('NF_SYS_PROCESS_RECORD_utf8.csv', names)
        self.assertNotIn('TBL_WFZBX_DATASOURCE_utf8.csv', names)
        self.assertIn('TBL_WFZBX_DATASOURCE.csv', names)
        for core in EXPECTED_CSV_FILES:
            self.assertIn(core, names)


class DataCleansingRelationalResolveTests(SimpleTestCase):
    def test_resolve_cleaned_and_raw_names(self):
        from services.data_cleansing.relational_load import resolve_source_file_from_name

        self.assertEqual(
            resolve_source_file_from_name('NF_SYS_PROCESS_cleaned.csv'),
            'NF_SYS_PROCESS.csv',
        )
        self.assertEqual(
            resolve_source_file_from_name('NF_SYS_PROCESS.csv'),
            'NF_SYS_PROCESS.csv',
        )
        self.assertIsNone(resolve_source_file_from_name('random_export.csv'))
        self.assertEqual(
            resolve_source_file_from_name('TBL_WFZBX_DATASOURCE.csv'),
            'TBL_WFZBX_DATASOURCE.csv',
        )


class DataCleansingUploadPathTests(SimpleTestCase):
    def test_uploads_file_key_resolves(self):
        from django.test.utils import override_settings
        import tempfile

        from services.data_cleansing.paths import resolve_file_key, uploads_dir

        with tempfile.TemporaryDirectory() as tmp:
            with override_settings(DATA_CLEANSING_ROOT=tmp):
                upl = uploads_dir()
                upl.mkdir(parents=True, exist_ok=True)
                sample = upl / 'my_data.csv'
                sample.write_text('a,b\n1,2\n', encoding='utf-8-sig')
                path = resolve_file_key('Uploads/my_data.csv')
                self.assertEqual(path.name, 'my_data.csv')

    def test_sanitize_csv_filename(self):
        from services.data_cleansing.upload import sanitize_csv_filename

        self.assertEqual(sanitize_csv_filename('report Q1.csv'), 'report_Q1.csv')
        self.assertEqual(sanitize_csv_filename('noext'), 'noext.csv')


class TicketAnalysisNewQaPoolGateTests(SimpleTestCase):
    def test_qa_pool_completed_or_running_after_analyze(self):
        from .ticket_analysis_new_qa_workflow import ticket_passes_qa_pool_gate

        at_queue = {
            'PERFORMMETHOD': 'To Analyze 1',
            'assign_to_display': 'ICS-SM-REQUESTANALYZE',
            'OPERATETIME': '2026-09-28 11:00:00',
        }
        after_pickup = {
            'PERFORMMETHOD': 'Accept',
            'ASSIGNTO': 'user:u1;',
            'WORKITEMNAME': 'Analyze ticket',
            'OPERATETIME': '2026-09-28 12:00:00',
        }
        self.assertTrue(ticket_passes_qa_pool_gate('Completed', [at_queue]))
        self.assertFalse(ticket_passes_qa_pool_gate('Running', [at_queue]))
        self.assertTrue(ticket_passes_qa_pool_gate('Running', [at_queue, after_pickup]))
        self.assertFalse(ticket_passes_qa_pool_gate('Aborted', [at_queue, after_pickup]))


class TicketAnalysisNewQueueEligibilityTests(SimpleTestCase):
    def test_queue_requires_create_manager_and_requestanalyze(self):
        from .ticket_analysis_new_import import _is_all_tickets_queue_eligible

        groups = {'g1': 'ICS-SM-REQUESTANALYZE'}
        draft = {
            'ticket_id': 'MCI-NR-20260928-00001',
            'ticket_type': 'NR',
            'status_bucket': 'Running',
            'process_id': 'p1',
        }
        to_manager = {
            'WORKITEMNAME': 'Manager Approve',
            'PERFORMMETHOD': 'To Manager Approve',
            'ASSIGNTO': 'user:manager;',
        }
        to_analyze = {
            'WORKITEMNAME': 'Analyze',
            'PERFORMMETHOD': 'To Analyze 1',
            'ASSIGNTO': 'group:g1;',
        }
        self.assertTrue(
            _is_all_tickets_queue_eligible(
                draft,
                [to_manager, to_analyze],
                principal='group:g1;',
                groups=groups,
            )
        )
        self.assertFalse(
            _is_all_tickets_queue_eligible(
                draft,
                [to_manager],
                principal='group:g1;',
                groups=groups,
            )
        )
        self.assertTrue(
            _is_all_tickets_queue_eligible(
                draft,
                [to_manager, to_analyze, {'PERFORMMETHOD': 'Accept'}],
                principal='group:g1;',
                groups=groups,
            )
        )


class TicketAnalysisNewListEnrichmentTests(SimpleTestCase):
    def test_all_tickets_skips_heavy_view_engine(self):
        from unittest.mock import patch

        from .models import TicketAnalysisNewDataView
        from .ticket_analysis_new_cache import enrich_tan_list_rows

        rows = [{'ticket_id': f'T-{index}', 'manager': '—', 'creator': '—'} for index in range(500)]
        with patch(
            'services.ticket_analysis_new_cache._enrich_rows_from_active_import',
        ) as import_enrich, patch(
            'services.ticket_analysis_new_cache._apply_published_sftp_view_overlay',
        ) as overlay, patch(
            'services.ticket_analysis_new_full_sftp.attach_full_sftp_to_rows',
        ) as attach:
            enrich_tan_list_rows(TicketAnalysisNewDataView.PAGE_ALL_TICKETS, rows)
        import_enrich.assert_called_once()
        overlay.assert_not_called()
        attach.assert_not_called()

    def test_actions_logs_runs_overlay_for_small_lists(self):
        from unittest.mock import patch

        from .models import TicketAnalysisNewDataView
        from .ticket_analysis_new_cache import enrich_tan_list_rows

        rows = [{'ticket_id': 'T-1', 'manager': '—', 'creator': '—'}]
        with patch(
            'services.ticket_analysis_new_cache._enrich_rows_from_active_import',
        ), patch(
            'services.ticket_analysis_new_cache._apply_published_sftp_view_overlay',
        ) as overlay, patch(
            'services.ticket_analysis_new_full_sftp.attach_full_sftp_to_rows',
        ):
            enrich_tan_list_rows(TicketAnalysisNewDataView.PAGE_ACTIONS_LOGS, rows)
        overlay.assert_called_once()


class TicketAnalysisNewAllTicketsDefinitionTests(SimpleTestCase):
    def test_unwrap_suggested_view_definition(self):
        from .ticket_analysis_new_cache import _unwrap_view_definition

        inner = {'base_source': 'NF_SYS_PROCESS.csv', 'joins': [], 'projections': []}
        wrapped = {'definition': inner, 'notes': []}
        self.assertEqual(_unwrap_view_definition(wrapped), inner)


class TicketAnalysisNewRelationalColumnTests(SimpleTestCase):
    def test_csv_id_maps_away_from_surrogate_identity(self):
        from .ticket_analysis_new_relational import (
            logical_column_name,
            physical_column_name,
        )

        self.assertEqual(physical_column_name('ID'), '_csv_ID')
        self.assertEqual(logical_column_name('_csv_ID'), 'ID')
        self.assertEqual(physical_column_name('OPTIONLABEL'), 'OPTIONLABEL')
        self.assertEqual(physical_column_name('i.ID'), 'i_ID')
        self.assertEqual(physical_column_name('i_ID'), 'i_ID')

    def test_formconf_headers_never_use_identity_physical_name(self):
        from .ticket_analysis_new_relational import physical_column_name

        headers = ['ID', 'OPTIONLABEL']
        physical = [physical_column_name(h) for h in headers]
        self.assertEqual(physical, ['_csv_ID', 'OPTIONLABEL'])
        self.assertNotIn('id', [p.casefold() for p in physical])

    def test_unique_logical_headers_dedupes_sanitized_collisions(self):
        from .ticket_analysis_new_relational import unique_logical_headers

        headers = ['i_ID', 'i.ID', 'i_PROCESSID', 'i_PROCESSID', 'ORDERID']
        self.assertEqual(unique_logical_headers(headers), ['i_ID', 'i_PROCESSID', 'ORDERID'])
