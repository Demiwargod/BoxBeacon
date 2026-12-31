/*
  Box Beacon - the line pictures: one for each heading in the menu, each area
  and each type of device, and a few for buttons.

  What it does: holds the drawings and puts one on the page. They're drawn
  here by hand, on a 24 by 24 grid, and none is anyone's logo. app/device_types.py
  says which picture each area and type has, by the names used here.
  What uses it: every page of the dashboard, and web.js, which draws them
  inside the circles on the Map and on the wall screen.
  What it needs: nothing else.
*/
"use strict";

const PICTURES = {
  overview: '<circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r="2"/><circle cx="15" cy="9" r="1.4"/><circle cx="14" cy="15" r="2.6"/><circle cx="8.5" cy="15.5" r="1.2"/>',
  router: '<rect x="3" y="12" width="18" height="7" rx="2"/><path d="M7 12V5M17 12V5"/><circle cx="7.5" cy="15.5" r=".8"/><circle cx="10.5" cy="15.5" r=".8"/>',
  firewall: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  switch: '<rect x="2.5" y="7" width="19" height="10" rx="2"/><path d="M6 13v-2M9 13v-2M12 13v-2M15 13v-2M18 13v-2"/>',
  map: '<circle cx="12" cy="12" r="2.6"/><circle cx="12" cy="3.8" r="1.6"/><circle cx="19.5" cy="8" r="1.6"/><circle cx="18" cy="18.5" r="1.6"/><circle cx="6" cy="18.5" r="1.6"/><circle cx="4.5" cy="8" r="1.6"/><path d="M12 9.4V5.4M14.3 10.7l3.7-2M13.9 13.9l3 3.4M10.1 13.9l-3 3.4M9.7 10.7L6 8.7"/>',
  plan: '<rect x="3" y="4" width="18" height="16" rx="1.5"/><path d="M12.5 4v7M3 11h9.5M12.5 14.5V20M12.5 17H21"/>',
  photo: '<path d="M4 7.5h3.4L9 5h6l1.6 2.5H20A1.5 1.5 0 0 1 21.5 9v8.5A1.5 1.5 0 0 1 20 19H4a1.5 1.5 0 0 1-1.5-1.5V9A1.5 1.5 0 0 1 4 7.5z"/><circle cx="12" cy="13" r="3.4"/>',
  pen: '<path d="M4 20l1-4.5L16 4.5l3.5 3.5L8.5 19z"/><path d="M13.5 7l3.5 3.5"/>',
  wifi: '<path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.5a9.5 9.5 0 0 1 13 0M8.6 16a5 5 0 0 1 6.8 0"/><circle cx="12" cy="19" r="1.2"/>',
  storage: '<ellipse cx="12" cy="5.5" rx="8" ry="2.8"/><path d="M4 5.5v13c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8v-13"/><path d="M4 12c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8"/>',
  computer: '<rect x="2.5" y="4" width="19" height="12.5" rx="2"/><path d="M8.5 20.5h7M12 16.5v4"/>',
  server: '<rect x="3.5" y="3.5" width="17" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="17" height="7" rx="1.5"/><circle cx="7.5" cy="7" r=".9"/><circle cx="7.5" cy="17" r=".9"/><path d="M12 7h5M12 17h5"/>',
  camera: '<path d="M3 8h12v8H3z"/><path d="M15 11l6-3v8l-6-3"/><circle cx="7" cy="12" r="1.6"/>',
  recorder: '<rect x="2.5" y="10" width="19" height="9" rx="2"/><circle cx="7" cy="14.5" r="1.6"/><path d="M11.5 14.5h6"/><path d="M8 10l2-5h4l2 5"/>',
  ups: '<rect x="3" y="6" width="16" height="13" rx="2"/><path d="M19 10.5h2v4h-2"/><path d="M11.5 8.5L8.5 13h4l-3 4.5"/>',
  mobile: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M10.5 18.5h3"/>',
  tablet: '<rect x="4.5" y="2.5" width="15" height="19" rx="2"/><path d="M10.5 18.5h3"/>',
  phone: '<path d="M3 10.6c0-7.4 18-7.4 18 0v1.9h-4.6V9.8a14 14 0 0 0-8.8 0v2.7H3z"/><path d="M8 12.5h8l2.4 8H5.6z"/><circle cx="12" cy="16.5" r="1.7"/>',
  printer: '<path d="M7 9V3.5h10V9"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v6.5H7z"/>',
  printer3d: '<path d="M4 3.5h16v17H4zM4 8h16M12 8v2.5"/><path d="M10.2 10.5h3.6L12 13.3z"/><path d="M8 17.3h8"/>',
  plug: '<path d="M8.5 3v5M15.5 3v5M6 8h12v3.5a6 6 0 0 1-12 0zM12 17.5V21"/>',
  smartswitch: '<rect x="4.5" y="3" width="15" height="18" rx="2"/><rect x="9" y="7" width="6" height="10" rx="1.2"/><path d="M9 12h6"/>',
  light: '<path d="M8.7 14.6a6.3 6.3 0 1 1 6.6 0v2.9H8.7zM10 20.7h4"/>',
  doorbell: '<rect x="7" y="2.5" width="10" height="19" rx="3"/><circle cx="12" cy="8" r="2"/><circle cx="12" cy="15.8" r="1.8"/>',
  alarm: '<path d="M6.5 10a5.5 5.5 0 0 1 11 0c0 4 1.5 5.5 1.5 5.5H5S6.5 14 6.5 10zM10 19a2.2 2.2 0 0 0 4 0"/>',
  heating: '<path d="M10 13.8V5a2 2 0 0 1 4 0v8.8a4 4 0 1 1-4 0zM12 9v7"/>',
  energy: '<path d="M13 2.5L5 13.5h6L10 21.5l8-11h-6z"/>',
  speaker: '<rect x="5.5" y="2.5" width="13" height="19" rx="2"/><circle cx="12" cy="14.5" r="3.6"/><circle cx="12" cy="6.8" r="1.2"/>',
  tv: '<rect x="2.5" y="4.5" width="19" height="13" rx="1.5"/><path d="M7 20.5h10"/>',
  hub: '<circle cx="12" cy="12" r="2.2"/><path d="M7.6 7.6a6.2 6.2 0 0 0 0 8.8M16.4 7.6a6.2 6.2 0 0 1 0 8.8M4.8 4.8a10.2 10.2 0 0 0 0 14.4M19.2 4.8a10.2 10.2 0 0 1 0 14.4"/>',
  appliance: '<rect x="4" y="2.5" width="16" height="19" rx="2"/><circle cx="12" cy="13.5" r="4.6"/><path d="M7.5 6h3"/><circle cx="16.2" cy="6" r=".8"/>',
  smart: '<rect x="7" y="7" width="10" height="10" rx="1.6"/><path d="M10 7V4M14 7V4M10 20v-3M14 20v-3M7 10H4M7 14H4M20 10h-3M20 14h-3"/>',
  container: '<path d="M12 3l8 4.3v9.4L12 21l-8-4.3V7.3z"/><path d="M4 7.3l8 4.3 8-4.3M12 11.6V21"/>',
  internet: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>',
  web: '<rect x="2.5" y="4" width="19" height="16" rx="2"/><path d="M2.5 8.5h19"/><path d="M7 14l2-2-2-2M11 15h5"/>',
  building: '<rect x="4.5" y="3" width="15" height="18" rx="1.5"/><path d="M8.5 7h2M13.5 7h2M8.5 11h2M13.5 11h2M8.5 15h2M13.5 15h2"/><path d="M10.5 21v-3h3v3"/>',
  apps: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
  backup: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v4h-4"/><path d="M12 8v4l3 2"/>',
  cloud: '<path d="M7 18.5a4.5 4.5 0 0 1-.6-9A6 6 0 0 1 18 10.6a4 4 0 0 1-.6 7.9z"/>',
  other: '<circle cx="5.5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="18.5" cy="12" r="1.6"/>',
  issues: '<path d="M4 5h16a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 20 17h-9l-4.5 4v-4H4a1.5 1.5 0 0 1-1.5-1.5v-9A1.5 1.5 0 0 1 4 5z"/><path d="M12 8v3.5M12 14v.1"/>',
  assist: '<path d="M20 11.5A8 8 0 0 0 6 6.8L4 9M4 4.5V9h4.5M4 12.5a8 8 0 0 0 14 4.7l2-2.2M20 19.5V15h-4.5"/><path d="m9.3 12 2 2 3.6-3.8"/>',
  maintenance: '<rect x="3" y="4.5" width="18" height="16" rx="2"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4M12 12.5v3l2 1.2"/>',
  new: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
  report: '<path d="M6 2.8h8.5L19 7.3v13.9H6z"/><path d="M14 3v5h5M9 12.5h7M9 16.5h5"/>',
  certificate: '<path d="M12 3l8 3v5.5c0 4.8-3.3 8-8 9.7-4.7-1.7-8-4.9-8-9.7V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  settings: '<path d="M3 7h9M18 7h3M3 17h3M12 17h9"/><circle cx="15" cy="7" r="2.6"/><circle cx="9" cy="17" r="2.6"/>',
  mute: '<path d="M6.5 10a5.5 5.5 0 0 1 11 0c0 4 1.5 5.5 1.5 5.5H5S6.5 14 6.5 10zM10 19a2.2 2.2 0 0 0 4 0M4 4l16 16"/>',
  find: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20.5 20.5"/>',
  back: '<path d="M14.5 5.5L8 12l6.5 6.5"/>',
  fold: '<path d="M9 5.5l6.5 6.5L9 18.5"/>',
};

/** A line picture, e.g. picture("storage"). */
const picture = (name, size = 18) =>
  `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
     stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PICTURES[name] || PICTURES.other}</svg>`;
