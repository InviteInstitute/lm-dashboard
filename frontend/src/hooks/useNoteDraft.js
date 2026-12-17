import React from "react";

// A manual retry after a lost reply is still the same note. A new edit or
// a new note (even with identical text) starts a separate request.
export function useNoteDraft(submit) {
  const [text, setText] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const request = React.useRef(null);

  function edit(value) {
    request.current = null;
    setText(value);
  }

  async function save() {
    if (saving || !text.trim()) return;
    setSaving(true);
    try {
      request.current ??= crypto.randomUUID();
      if (await submit(text.trim(), request.current)) edit("");
    } finally {
      setSaving(false);
    }
  }

  return { text, edit, save, saving };
}
