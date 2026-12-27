// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { DomainSelector } from "@web/core/domain_selector/domain_selector";
import { registry } from "@web/core/registry";
import { DomainField, domainField } from "@web/views/fields/domain/domain_field";

/** Without Odoo's switch "Include archived": a campaign has a field for that. A filter that
 *  has the condition keeps it, as a rule like the others. */
class CampaignDomainSelector extends DomainSelector {
    getShowArchivedCheckBox() {
        return false;
    }
}

class CampaignDomainField extends DomainField {
    static components = { ...DomainField.components, DomainSelector: CampaignDomainSelector };
}

registry.category("fields").add("pan_domain", { ...domainField, component: CampaignDomainField });
