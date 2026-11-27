import { useState } from 'react';
import { NativeSelect, Stack, TextInput } from '@mantine/core';

export default function ProviderModelField({ label, options, value = '', allowDefault = false, onChange }) {
  const [editingCustom, setEditingCustom] = useState(false);
  const models = Array.isArray(options) ? options : [];
  const custom = editingCustom || (Boolean(value) && !models.some((model) => model.id === value));

  return (
    <Stack gap="xs" miw={0}>
      <NativeSelect
        label={label}
        value={custom ? 'custom' : value ? `model:${value}` : ''}
        onChange={(event) => {
          const choice = event.currentTarget.value;
          setEditingCustom(choice === 'custom');
          if (choice !== 'custom') onChange(choice.slice('model:'.length));
        }}
      >
        {(allowDefault || !value) && <option value="" disabled={!allowDefault}>{allowDefault ? 'Use CLI default' : 'Choose a model'}</option>}
        {models.map(({ id, label: name }) => <option key={id} value={`model:${id}`}>{name || id}</option>)}
        <option value="custom">Custom model ID</option>
      </NativeSelect>
      {custom && (
        <TextInput
          label={`Custom ${label} ID`}
          value={value}
          autoCapitalize="none"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          onFocus={() => setEditingCustom(true)}
          onChange={(event) => onChange(event.currentTarget.value)}
        />
      )}
    </Stack>
  );
}
