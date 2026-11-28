"""The list of saved conversations in the sidebar: open one, or delete it."""

import streamlit as st

import backend_client


def show(current_id: str, on_open, on_deleted_current) -> None:
    try:
        conversations = backend_client.list_conversations()
    except backend_client.BackendError as error:
        st.warning(str(error))
        return
    if not conversations:
        return

    st.subheader("Previous conversations")
    for conversation in conversations:
        is_current = conversation["id"] == current_id
        open_column, delete_column = st.columns([5, 1], vertical_alignment="center")
        open_column.button(conversation["title"], key=f"open-{conversation['id']}", on_click=on_open,
                           args=(conversation["id"],), type="primary" if is_current else "secondary",
                           use_container_width=True, help=f"{conversation['questions']} questions")
        with delete_column.popover("🗑", help="Delete this conversation"):
            st.caption("Delete this conversation? This cannot be undone.")
            if st.button("Delete", key=f"delete-{conversation['id']}", type="primary"):
                backend_client.delete_conversation(conversation["id"])
                if is_current:
                    on_deleted_current()
                st.rerun()
