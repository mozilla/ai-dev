"""Tests for the prompt text that lists a run's attachments."""

from pathlib import Path

from hackbot_runtime import input_attachments_prompt


def test_no_attachments_add_nothing_to_the_prompt():
    assert input_attachments_prompt([]) == ""


def test_attachments_are_listed_by_path():
    prompt = input_attachments_prompt([Path("/in/notes.txt"), Path("/in/shot.png")])

    assert "- /in/notes.txt\n- /in/shot.png\n" in prompt
    assert prompt.endswith("\n\n")
