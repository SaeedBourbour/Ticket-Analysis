from django.db import migrations, models


class Migration(migrations.Migration):
    """Add Workflow choice to TicketAnalysisNewPickup.status (state only; CharField unchanged)."""

    dependencies = [
        ('services', '0120_todo_dependency_extend_backlog'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AlterField(
                    model_name='ticketanalysisnewpickup',
                    name='status',
                    field=models.CharField(
                        choices=[
                            ('active', 'Active'),
                            ('released', 'Released'),
                            ('workflow', 'Workflow'),
                        ],
                        default='active',
                        max_length=16,
                    ),
                ),
            ],
        ),
    ]
