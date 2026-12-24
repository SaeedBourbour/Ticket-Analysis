import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, ROOT)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')
import django

django.setup()
from django.db import connection


def fetch(sql):
    with connection.cursor() as c:
        c.execute(sql)
        return c.fetchall()


print(
    'sample empty:',
    fetch(
        """
        SELECT TOP 5 r.[PROCESSID], r.[Ticket ID], r.[Ticket Type]
        FROM dbo.tan_workflow_steps_report r WITH (NOLOCK)
        WHERE NULLIF(r.[Description], N'') IS NULL
        """
    ),
)
print(
    'false empty (desc exists):',
    fetch(
        """
        SELECT COUNT(*) FROM (
          SELECT DISTINCT CONVERT(nvarchar(256), r.[PROCESSID]) AS pid
          FROM dbo.tan_workflow_steps_report r WITH (NOLOCK)
          WHERE NULLIF(r.[Description], N'') IS NULL
        ) x
        WHERE EXISTS (
          SELECT 1 FROM dbo.tan_ticket_descriptions_live d WITH (NOLOCK)
          WHERE d.process_id = x.pid
        )
        """
    ),
)
print(
    'step_pids vs desc_pids:',
    fetch(
        """
        SELECT
          (SELECT COUNT(DISTINCT [PROCESSID]) FROM dbo.tan_workflow_steps_report WITH (NOLOCK)),
          (SELECT COUNT(*) FROM dbo.tan_ticket_descriptions_live WITH (NOLOCK))
        """
    ),
)
print(
    'longest desc:',
    fetch(
        """
        SELECT TOP 1 LEN([Description]), DATALENGTH([Description])
        FROM dbo.VW_TAN_WORKFLOW_STEPS WITH (NOLOCK)
        WHERE NULLIF([Description], N'') IS NOT NULL
        ORDER BY LEN([Description]) DESC
        """
    ),
)
print(
    'objects:',
    fetch(
        """
        SELECT o.name, o.type_desc
        FROM sys.objects o
        WHERE o.name IN (
          'tan_workflow_steps_report',
          'VW_TAN_WORKFLOW_STEPS',
          'VW_TAN_PBI_WORKFLOW_STEPS',
          'VW_TAN_PBI_WORKFLOW_STEPS_ALL'
        )
        ORDER BY o.name
        """
    ),
)
