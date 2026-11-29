import { defaultVariantColorsResolver } from '@mantine/core';

export const DEFAULT_PALETTE = 'forest';
export const WORKSPACE_PALETTES = {
  forest: {
    label: 'Forest',
    accentRamp: ['#edf8ee', '#d6f0df', '#acdfc5', '#85caad', '#4da68a', '#21866b', '#006855', '#005947', '#074a3d', '#083d32'],
  },
  'harbour-blue': {
    label: 'Harbour Blue',
    preferredMode: 'light',
    accentRamp: ['#f2f6fe', '#e2eaf9', '#cbdcf9', '#a8c6f7', '#79a4e8', '#477ac3', '#1e4e8c', '#1a4377', '#18355d', '#10203a'],
    light: {
      canvas: '#f7f8fb', surface: '#eef1f7', raised: '#ffffff', text: '#16233c',
      muted: '#4b5b74', divider: '#ccd6e4', inputLine: '#6f83a0', wash: '#e2eaf9', onAccent: '#ffffff',
    },
    dark: {
      canvas: '#141d2c', surface: '#233149', raised: '#1b273a', text: '#edf3ff',
      muted: '#b4c2d9', divider: '#3b4d69', inputLine: '#7e94b5', wash: '#2a4163', onAccent: '#10203a',
    },
  },
  'clay-and-oat': {
    label: 'Clay & Oat',
    preferredMode: 'light',
    accentRamp: ['#fdf1e9', '#f8e3d8', '#f5cbb5', '#f0a882', '#de865c', '#c5673d', '#a2451f', '#8a3a19', '#6b2e15', '#2a1409'],
    light: {
      canvas: '#fbf6f1', surface: '#f4ece4', raised: '#fffdfa', text: '#2b211c',
      muted: '#5f5248', divider: '#e3d5c8', inputLine: '#957f6c', wash: '#f8e3d8', onAccent: '#fff8f3',
    },
    dark: {
      canvas: '#231a17', surface: '#362820', raised: '#2c211c', text: '#fff2e7',
      muted: '#d4baaa', divider: '#5f4639', inputLine: '#a58a78', wash: '#4a3025', onAccent: '#2a1409',
    },
  },
  'graphite-rose': {
    label: 'Graphite Rose',
    preferredMode: 'dark',
    accentRamp: ['#fdf1f5', '#f9e1e9', '#ffd1df', '#ffa7c0', '#e684a3', '#c66183', '#9b365b', '#862b4d', '#64213a', '#311520'],
    light: {
      canvas: '#faf7f8', surface: '#f2eaee', raised: '#ffffff', text: '#2c2027',
      muted: '#644f5a', divider: '#ddccd5', inputLine: '#94788a', wash: '#f9e1e9', onAccent: '#ffffff',
    },
    dark: {
      canvas: '#18191d', surface: '#24252c', raised: '#1d1e24', text: '#f5f1f3',
      muted: '#b6b0bc', divider: '#44434d', inputLine: '#8a8794', wash: '#392934', onAccent: '#311520',
    },
  },
  newsprint: {
    label: 'Newsprint',
    preferredMode: 'light',
    accentRamp: ['#f5f5f3', '#e9e9e7', '#e1e1df', '#d7d7d4', '#9c9c99', '#5b5b59', '#292929', '#242424', '#202020', '#161616'],
    light: {
      canvas: '#f8f8f6', surface: '#ebebe8', raised: '#ffffff', text: '#202020',
      muted: '#575757', divider: '#cdcdca', inputLine: '#7e7e7c', wash: '#dfdfdd', onAccent: '#ffffff',
    },
    dark: {
      canvas: '#151515', surface: '#212121', raised: '#1a1a1a', text: '#f3f3f1',
      muted: '#b8b8b5', divider: '#3d3d3b', inputLine: '#858583', wash: '#343434', onAccent: '#181818',
    },
  },
  'carbon-lime': {
    label: 'Carbon Lime',
    preferredMode: 'dark',
    accentRamp: ['#f6ffe0', '#effab8', '#e2fa95', '#cbf36a', '#a7ce45', '#749c27', '#426015', '#364e13', '#283e19', '#1d290f'],
    light: {
      canvas: '#f6f8f2', surface: '#edf1e8', raised: '#ffffff', text: '#23301d',
      muted: '#52604a', divider: '#ced8c7', inputLine: '#78876d', wash: '#e3edce', onAccent: '#ffffff',
    },
    dark: {
      canvas: '#151914', surface: '#212820', raised: '#1a2019', text: '#f3f8ef',
      muted: '#b2bfb0', divider: '#445042', inputLine: '#869482', wash: '#303d22', onAccent: '#1d290f',
    },
  },
  'alloy-and-vermilion': {
    label: 'Alloy & Vermilion',
    preferredMode: 'light',
    accentRamp: ['#fff3ee', '#fbeae6', '#ffc2b3', '#ff9c83', '#ef785e', '#d9583e', '#c33120', '#a32b1d', '#7a2619', '#34140d'],
    light: {
      canvas: '#f5f6f7', surface: '#ffffff', raised: '#ffffff', text: '#16181b',
      muted: '#555d67', divider: '#d3d8de', inputLine: '#737f8e', wash: '#fbeae6', onAccent: '#ffffff',
    },
    dark: {
      canvas: '#171a1d', surface: '#262a30', raised: '#20242a', text: '#f6f7f9',
      muted: '#b4bec9', divider: '#454c56', inputLine: '#8794a2', wash: '#432a27', onAccent: '#34140d',
    },
  },
};

const accentNames = ['teal', 'violet', 'blue', 'indigo'];

export function getWorkspaceAccentColors(palette) {
  return Object.fromEntries(accentNames.map(name => [name, palette.accentRamp]));
}

export function workspaceVariantColors(input) {
  const colors = defaultVariantColorsResolver(input);
  if (input.variant === 'filled' && accentNames.includes(input.color ?? input.theme.primaryColor)) {
    return { ...colors, color: 'var(--app-on-primary)' };
  }
  return colors;
}

function schemeVariables(scheme, accent) {
  const variables = {
    '--app-canvas': scheme.canvas,
    '--app-surface': scheme.surface,
    '--app-raised': scheme.raised,
    '--app-sidebar': scheme.surface,
    '--app-text': scheme.text,
    '--app-muted': scheme.muted,
    '--app-divider': scheme.divider,
    '--app-input-line': scheme.inputLine,
    '--app-primary': accent,
    '--app-on-primary': scheme.onAccent,
    '--app-accent-wash': scheme.wash,
    '--mantine-color-body': 'var(--app-canvas)',
    '--mantine-color-text': 'var(--app-text)',
    '--mantine-color-anchor': 'var(--app-primary)',
    '--mantine-color-default': 'var(--app-surface)',
    '--mantine-color-default-color': 'var(--app-text)',
    '--mantine-color-default-hover': 'var(--app-hover)',
    '--mantine-color-default-border': 'var(--app-divider)',
    '--mantine-primary-color-contrast': 'var(--app-on-primary)',
    '--mantine-color-success': 'var(--mantine-color-green-text)',
  };
  for (const name of accentNames) {
    Object.assign(variables, {
      [`--mantine-color-${name}-6`]: 'var(--app-primary)',
      [`--mantine-color-${name}-text`]: 'var(--app-primary)',
      [`--mantine-color-${name}-filled-hover`]: 'var(--app-primary-hover)',
      [`--mantine-color-${name}-light`]: 'var(--app-accent-wash)',
      [`--mantine-color-${name}-light-hover`]: 'var(--app-hover)',
      [`--mantine-color-${name}-light-color`]: 'var(--app-primary)',
      [`--mantine-color-${name}-outline`]: 'var(--app-primary)',
    });
  }
  return variables;
}

export function workspacePaletteVariables(palette) {
  return {
    variables: {
      '--palette-art-dark': palette.accentRamp[8],
      '--palette-art-light': palette.accentRamp[3],
    },
    light: schemeVariables(palette.light, palette.accentRamp[6]),
    dark: schemeVariables(palette.dark, palette.accentRamp[3]),
  };
}
