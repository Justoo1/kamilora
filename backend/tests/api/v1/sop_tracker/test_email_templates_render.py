"""Render each Jinja2 template and assert key strings appear.

No SMTP, no Celery — just the rendering layer.
"""

from api.v1.sop_tracker.services.email_templates import render_template


def test_render_employee_reminder():
    html = render_template(
        "sop_reminder_employee.html",
        employee_name="Dr. Elena Marquez",
        document_name="Clinical Sample Handling SOP",
        document_code="QC-LAB:001:03",
        days_left=3,
        reading_url="https://example.com/readings/abc",
    )
    assert "Dr. Elena Marquez" in html
    assert "Clinical Sample Handling SOP" in html
    assert "QC-LAB:001:03" in html
    assert "3 days" in html  # plural branch
    assert 'href="https://example.com/readings/abc"' in html


def test_render_employee_reminder_single_day_uses_singular():
    html = render_template(
        "sop_reminder_employee.html",
        employee_name="X",
        document_name="Y",
        document_code="Z",
        days_left=1,
        reading_url="https://example.com",
    )
    assert "1 day" in html
    assert "1 days" not in html


def test_render_manager_reminder():
    html = render_template(
        "sop_reminder_manager.html",
        manager_name="Alice Manager",
        employees=[
            {
                "name": "Bob",
                "document_name": "SOP A",
                "document_code": "SA:001:01",
                "days_left": 3,
            },
            {
                "name": "Carol",
                "document_name": "SOP B",
                "document_code": "SB:002:02",
                "days_left": 3,
            },
        ],
    )
    assert "Alice Manager" in html
    assert "Bob" in html and "SOP A" in html and "SA:001:01" in html
    assert "Carol" in html and "SOP B" in html and "SB:002:02" in html


def test_render_manager_last_warning():
    html = render_template(
        "sop_reminder_manager_last.html",
        manager_name="Alice Manager",
        employee_name="Bob Engineer",
        document_name="Critical SOP",
        document_code="CR:001:01",
    )
    assert "Alice Manager" in html
    assert "Bob Engineer" in html
    assert "Critical SOP" in html
    assert "CR:001:01" in html
    assert "tomorrow" in html.lower()


def test_autoescape_protects_against_html_injection():
    """Variables interpolated into HTML templates should be escaped."""
    html = render_template(
        "sop_reminder_employee.html",
        employee_name="<script>alert('xss')</script>",
        document_name="Y",
        document_code="Z",
        days_left=1,
        reading_url="https://example.com",
    )
    assert "<script>alert('xss')</script>" not in html
    # The escaped form should appear instead:
    assert "&lt;script&gt;" in html
