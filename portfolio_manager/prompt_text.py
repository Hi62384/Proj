"""Shared rendering for copied and integrated project prompts."""

def configure_project_day_limit(prompt, days):
    """Update the template's shared project window without changing a record snapshot."""
    replacements = (
        ('2 days to 3 weeks (2–21 calendar days total)', f'up to {days} calendar days total'),
        ('2 days to 3 weeks total', f'up to {days} calendar days total'),
        ('2–21 calendar days total', f'up to {days} calendar days total'),
        ('2–21-day', f'{days}-day'),
        ('2–21 days', f'up to {days} days'),
        ('another three weeks for each phase', 'a new full window for each phase'),
        ('{ "minimum": 2, "maximum": 21 }',
         '{ "minimum": ' + str(min(2, days)) + ', "maximum": ' + str(days) + ' }'),
    )
    for old, new in replacements:
        prompt = prompt.replace(old, new)
    return prompt
