# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Marketing Automation: SMS",
    "summary": "Text messages as an activity of a campaign",
    "version": "19.0.1.4.0",
    "category": "Marketing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-marketing-automation",
    "license": "LGPL-3",
    "depends": ["pan_marketing_automation", "mass_mailing_sms"],
    "data": [
        "data/mailing_actions.xml",
        "views/automation_configuration_step_views.xml",
        "views/mailing_mailing_views.xml",
    ],
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "auto_install": True,
}
