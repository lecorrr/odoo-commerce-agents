import { Component, onMounted, onPatched, onWillUnmount, signal, useProps } from "@odoo/owl";

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatDateTime } from "@web/views/fields/formatters";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * The messages of a conversation as chat bubbles. When the server says that this conversation
 * changed, the record is read again and what the operator is typing stays in place.
 */
export class AssistantChatField extends Component {
    static template = "commerce_assistant.ChatField";
    props = useProps(standardFieldProps);

    setup() {
        this.scrollerRef = signal.ref();
        this.shown = 0;
        const bus = useService("bus_service");
        const reload = ({ id }) => {
            if (id === this.props.record.resId) {
                this.props.record.safeLoad();
            }
        };
        onMounted(() => {
            bus.subscribe("assistant_conversation", reload);
            this.showLatest();
        });
        onPatched(() => this.showLatest());
        onWillUnmount(() => bus.unsubscribe("assistant_conversation", reload));
    }

    get messages() {
        return this.props.record.data[this.props.name].records.map(({ id, data }) => ({
            ...data,
            key: id,
            time: formatDateTime(data.sent_at, { showSeconds: false }),
        }));
    }

    /** Scroll down when a message was added, and leave the operator alone otherwise. */
    showLatest() {
        const count = this.messages.length;
        const scroller = this.scrollerRef();
        if (scroller && count !== this.shown) {
            this.shown = count;
            scroller.scrollTop = scroller.scrollHeight;
        }
    }
}

registry.category("fields").add("assistant_chat", {
    component: AssistantChatField,
    supportedTypes: ["one2many"],
    relatedFields: [
        { name: "author", type: "selection" },
        { name: "text", type: "text" },
        { name: "sent_at", type: "datetime" },
        { name: "delivery", type: "selection" },
        { name: "delivery_error", type: "char" },
    ],
});
