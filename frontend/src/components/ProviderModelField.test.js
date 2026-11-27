import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MantineProvider } from '@mantine/core';
import { createServer } from 'vite';

test('model fields display catalog choices, the blank CLI default and saved custom IDs', async (t) => {
  const vite = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' });
  t.after(() => vite.close());
  const { default: ModelField } = await vite.ssrLoadModule('/src/components/ProviderModelField.jsx');
  const render = (props) => renderToStaticMarkup(createElement(MantineProvider, null,
    createElement(ModelField, { label: 'Google Gemini model', ...props })));

  const models = [{ id: 'gemini-example', label: 'Gemini Example' }, { id: 'custom', label: 'Model named custom' }];
  const defaultHtml = render({ value: '', options: models, allowDefault: true });
  assert.match(defaultHtml, /<option value="" selected="">Use CLI default<\/option>/);
  assert.match(defaultHtml, /<option value="model:gemini-example">Gemini Example<\/option>/);
  assert.match(defaultHtml, /<option value="model:custom">Model named custom<\/option>/);
  assert.doesNotMatch(defaultHtml, /Custom Google Gemini model ID/);

  const listedHtml = render({ value: 'gemini-example', options: models });
  assert.match(listedHtml, /<option value="model:gemini-example" selected="">Gemini Example<\/option>/);
  assert.doesNotMatch(listedHtml, /Use CLI default/);

  for (const options of [undefined, [], models]) {
    const customHtml = render({ value: 'accounts/example/models/Fine-Tuned', options, allowDefault: true });
    assert.match(customHtml, /<option value="custom" selected="">Custom model ID<\/option>/);
    assert.match(customHtml, /Custom Google Gemini model ID/);
    assert.match(customHtml, /value="accounts\/example\/models\/Fine-Tuned"/);
  }
});
