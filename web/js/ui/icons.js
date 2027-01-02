/* Single-color SVG icons (currentColor, non-scaling-stroke).
 * Nothing style strictly enforces 1.5px monoline outline icons (no filled icons).
 */

function svg(body, { cls = "ico", stroke = 1.75, filled = false } = {}) {
  const fillAttr = filled ? "currentColor" : "none";
  const strokeAttr = filled ? "none" : "currentColor";
  return `<svg class="${cls}" viewBox="0 0 24 24" fill="${fillAttr}" stroke="${strokeAttr}" stroke-width="${stroke}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body.replace(/<(path|circle|rect|line|polyline|polygon)/g, '<$1 vector-effect="non-scaling-stroke"')}</svg>`;
}

const NAV_PATHS = {
  radar: {
    outline: '<circle cx="12" cy="12" r="9"/><path d="M12 3v9l5 3"/>',
    solid: '<path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2Zm5.5 13.8a1 1 0 0 1-1.4.2L11.4 13A1 1 0 0 1 11 12.2V6.5a1 1 0 0 1 2 0v5.2l4.3 2.7a1 1 0 0 1 .2 1.4Z"/>',
  },
  download: {
    outline: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    solid: '<path d="M12 2a1 1 0 0 1 1 1v9.59l2.3-2.3a1 1 0 0 1 1.4 1.42l-4 4a1 1 0 0 1-1.4 0l-4-4a1 1 0 0 1 1.4-1.42L11 12.59V3a1 1 0 0 1 1-1ZM4 16a1 1 0 0 1 1 1v2h14v-2a1 1 0 1 1 2 0v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a1 1 0 0 1 1-1Z"/>',
  },
  pulse: {
    outline: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    solid: '<path d="M9 2a1 1 0 0 1 .95.69L15 18.84l2.05-6.15A1 1 0 0 1 18 12h4a1 1 0 1 1 0 2h-3.28l-2.77 8.32a1 1 0 0 1-1.9 0L9 6.16 6.95 12.31A1 1 0 0 1 6 13H2a1 1 0 1 1 0-2h3.28l2.77-8.31A1 1 0 0 1 9 2Z"/>',
  },
  sliders: {
    outline: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="2" y1="14" x2="6" y2="14"/><line x1="10" y1="8" x2="14" y2="8"/><line x1="18" y1="16" x2="22" y2="16"/>',
    solid: '<path d="M4 2a1 1 0 0 1 1 1v9h2a1 1 0 1 1 0 2H5v7a1 1 0 1 1-2 0v-7H1a1 1 0 1 1 0-2h2V3a1 1 0 0 1 1-1Zm8 0a1 1 0 0 1 1 1v3h2a1 1 0 1 1 0 2h-2v13a1 1 0 1 1-2 0V8H9a1 1 0 0 1 0-2h2V3a1 1 0 0 1 1-1Zm8 0a1 1 0 0 1 1 1v11h2a1 1 0 1 1 0 2h-2v5a1 1 0 1 1-2 0v-5h-2a1 1 0 1 1 0-2h2V3a1 1 0 0 1 1-1Z"/>',
  },
  globe: {
    outline: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/>',
    solid: '<path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2Zm6.9 9h-2.9a14.4 14.4 0 0 0-1.3-5.2A8 8 0 0 1 18.9 11ZM12 4.1A12.3 12.3 0 0 1 14 11h-4a12.3 12.3 0 0 1 2-6.9ZM9.3 5.8A14.4 14.4 0 0 0 8 11H5.1a8 8 0 0 1 4.2-5.2ZM5.1 13H8a14.4 14.4 0 0 0 1.3 5.2A8 8 0 0 1 5.1 13Zm6.9 6.9A12.3 12.3 0 0 1 10 13h4a12.3 12.3 0 0 1-2 6.9Zm2.7-1.7A14.4 14.4 0 0 0 16 13h2.9a8 8 0 0 1-4.2 5.2Z"/>',
  },
  terminal: {
    outline: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m7 9 3 3-3 3"/><line x1="12" y1="15" x2="17" y2="15"/>',
    solid: '<path d="M4 3h16a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm2.3 5.3a1 1 0 0 0 0 1.4L8.59 12l-2.3 2.3a1 1 0 1 0 1.42 1.4l3-3a1 1 0 0 0 0-1.4l-3-3a1 1 0 0 0-1.42 0ZM12 14a1 1 0 1 0 0 2h5a1 1 0 1 0 0-2h-5Z"/>',
  },
  settings: {
    outline: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    solid: '<path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  },
};

const ACTION_PATHS = {
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8"/><path d="M12 17v4"/>',
  bolt: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
  save: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>',
  refresh: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
  trash: '<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
  play: '<polygon points="6 4 20 12 6 20 6 4"/>',
};

export function navIcon(name, active = false, uiStyle = "apple") {
  const pair = NAV_PATHS[name];
  if (!pair) return "";
  const useSolid = active && uiStyle !== "nothing";
  const stroke = uiStyle === "nothing" ? 1.5 : useSolid ? 0 : 1.75;
  return svg(useSolid ? pair.solid : pair.outline, { cls: "ico", stroke, filled: useSolid });
}

export function icon(name, cls = "ico-sm", stroke = 1.65) {
  const body = ACTION_PATHS[name];
  return body ? svg(body, { cls, stroke, filled: false }) : "";
}
