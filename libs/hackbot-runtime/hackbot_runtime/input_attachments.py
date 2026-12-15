"""Tell the model about the files its run was started with."""

from pathlib import Path


def input_attachments_prompt(files: list[Path]) -> str:
    """List where the run's attachments were downloaded, or "" if none were."""
    if not files:
        return ""
    listing = "\n".join(f"- {path}" for path in files)
    return (
        "The request came with these attached files. Open any that help with "
        "the task:\n"
        f"{listing}\n\n"
    )
