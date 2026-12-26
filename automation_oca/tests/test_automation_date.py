# Copyright 2024 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import datetime

from freezegun import freeze_time

from .common import AutomationTestCase


class TestAutomationDate(AutomationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.date_field = cls.env["ir.model.fields"].create(
            {
                "name": "x_date",
                "field_description": "Date",
                "model_id": cls.env.ref("base.model_res_partner").id,
                "ttype": "date",
            }
        )

    def test_schedule_date_force(self):
        partner_01 = self.env["res.partner"].create(
            {
                "name": "Demo partner",
                "comment": "Demo",
                "email": "test@test.com",
                "x_date": "2025-01-01",
            }
        )
        with freeze_time("2024-01-01 00:00:00"):
            activity = self.create_server_action(
                trigger_date_kind="date",
                trigger_date_field_id=self.date_field.id,
                trigger_interval=1,
                trigger_interval_type="days",
            )
            self.configuration.editable_domain = f"[('id', '=', {partner_01.id})]"
            self.configuration.start_automation()
            self.env["automation.configuration"].cron_automation()
            record_activity = self.env["automation.record.step"].search(
                [("configuration_step_id", "=", activity.id)]
            )
            self.assertEqual("scheduled", record_activity.state)
            self.assertEqual(record_activity.scheduled_date, datetime(2025, 1, 2))
