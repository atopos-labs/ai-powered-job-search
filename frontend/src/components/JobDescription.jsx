import { Typography } from '@mantine/core';
import { createElement, Fragment } from 'react';

const BLOCK_TAGS = new Set(['address', 'blockquote', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'li', 'ol', 'p', 'ul']);
const ALLOWED_TAGS = new Set([
  'address', 'blockquote', 'br', 'b', 'div', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr',
  'i', 'li', 'ol', 'p', 'span', 'strong', 'u', 'ul',
]);
const DROP_TAGS = new Set(['iframe', 'object', 'script', 'style', 'svg', 'math']);

function parseDescription(value) {
  if (typeof DOMParser === 'undefined') return null;
  return new DOMParser().parseFromString(String(value || ''), 'text/html').body;
}

function renderNode(node, key) {
  if (node.nodeType === 3) return node.nodeValue;
  if (node.nodeType !== 1 || DROP_TAGS.has(node.tagName.toLowerCase())) return null;

  const children = Array.from(node.childNodes, (child, index) => renderNode(child, `${key}-${index}`));
  const tag = node.tagName.toLowerCase();
  if (tag === 'br') return createElement('br', { key });
  if (!ALLOWED_TAGS.has(tag)) return createElement(Fragment, { key }, ...children);
  return createElement(tag, { key }, ...children);
}

export function jobDescriptionAsText(value) {
  const body = parseDescription(value);
  if (!body) return String(value || '');

  const visit = (node) => {
    if (node.nodeType === 3) return node.nodeValue;
    if (node.nodeType !== 1 || DROP_TAGS.has(node.tagName.toLowerCase())) return '';
    const tag = node.tagName.toLowerCase();
    if (tag === 'br') return '\n';
    if (tag === 'hr') return '\n\n';
    const content = Array.from(node.childNodes, visit).join('');
    if (tag === 'li') return `• ${content.trim()}\n`;
    return BLOCK_TAGS.has(tag) ? `${content.trim()}\n\n` : content;
  };

  return Array.from(body.childNodes, visit).join('').replace(/[\t ]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
}

export default function JobDescription({ value }) {
  const body = parseDescription(value);
  if (!body) return <Typography>{value || ''}</Typography>;

  return (
    <Typography>
      {Array.from(body.childNodes, (node, index) => renderNode(node, `description-${index}`))}
    </Typography>
  );
}
