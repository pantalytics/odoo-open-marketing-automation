import {KanbanRecord} from "@web/views/kanban/kanban_record";

export class AutomationKanbanRecord extends KanbanRecord {
    get renderingContext() {
        return {
            ...super.renderingContext,
            read_only_mode: this.props.readonly,
        };
    }
    addNewChild(params) {
        this.env.onAddActivity({
            context: {
                default_parent_id: this.props.record.data.id,
                default_trigger_type: params.trigger_type,
            },
        });
    }
}
