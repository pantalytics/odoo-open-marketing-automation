# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Marketing Automation",
    "summary": "Campaigns that send mailings, follow up on who opened or clicked, and plan activities by themselves",
    "version": "19.0.1.5.1",
    "category": "Marketing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-marketing-automation",
    "license": "LGPL-3",
    "depends": ["automation_oca", "mass_mailing"],
    "data": [
        "security/pan_marketing_automation_security.xml",
        "security/ir.model.access.csv",
        "data/mailing_actions.xml",
        "data/starter_mails.xml",
        "wizards/wizard_views.xml",
        "views/automation_configuration_views.xml",
        "views/automation_configuration_step_views.xml",
        "views/automation_record_views.xml",
        "views/link_tracker_views.xml",
        "views/mailing_mailing_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": ["pan_marketing_automation/static/src/campaign/**/*"],
        # Where Odoo keeps its graph view.
        "web.assets_backend_lazy": ["pan_marketing_automation/static/src/reports/**/*"],
    },
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "application": True,
}
