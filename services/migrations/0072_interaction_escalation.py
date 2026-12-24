# Escalation engagement type + escalate_to on interaction logs.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0071_action_follow_up_option'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisinteractionlog',
            name='escalate_to',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Person escalated to (escalation logs only).',
                max_length=256,
                verbose_name='Escalate to',
            ),
        ),
        migrations.AlterField(
            model_name='ticketanalysisinteractioncount',
            name='interaction_type',
            field=models.CharField(
                choices=[
                    ('phone', 'Phone call'),
                    ('email', 'Email'),
                    ('meeting', 'Meeting'),
                    ('escalation', 'Escalation'),
                ],
                max_length=16,
                verbose_name='Interaction type',
            ),
        ),
        migrations.AlterField(
            model_name='ticketanalysisinteractionlog',
            name='interaction_type',
            field=models.CharField(
                choices=[
                    ('phone', 'Phone call'),
                    ('email', 'Email'),
                    ('meeting', 'Meeting'),
                    ('escalation', 'Escalation'),
                ],
                max_length=16,
                verbose_name='Interaction type',
            ),
        ),
    ]
