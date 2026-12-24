from pathlib import Path

p = Path(r'H:\WF_Project_Phaze01\WF_Final\ServiceManager\services\ticket_analysis_new_import.py')
text = p.read_text(encoding='utf-8')
needle = (
    "        logger.exception('QA live queue refresh failed')\n"
    "\n"
    "\n"
    "def _flush_relational_raw_store("
)
insert = (
    "        logger.exception('QA live queue refresh failed')\n"
    "    try:\n"
    "        from .ticket_analysis_new_descriptions import refresh_ticket_descriptions_live\n"
    "\n"
    "        refresh_ticket_descriptions_live()\n"
    "    except Exception:\n"
    "        logger.exception('Ticket descriptions live refresh failed')\n"
    "    try:\n"
    "        from .ticket_analysis_new_workflow_report import refresh_workflow_steps_report\n"
    "\n"
    "        refresh_workflow_steps_report()\n"
    "    except Exception:\n"
    "        logger.exception('Workflow steps report materialize failed')\n"
    "\n"
    "\n"
    "def _flush_relational_raw_store("
)
if needle not in text:
    raise SystemExit('needle missing')
if 'refresh_workflow_steps_report()' in text[text.find('def _deploy_bi_view_quiet'): text.find('def _flush_relational_raw_store')]:
    raise SystemExit('already patched')
p.write_text(text.replace(needle, insert, 1), encoding='utf-8', newline='\n')
print('patched OK')
