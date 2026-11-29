/* Describe the rule lookup using only the records visible in a replay. */
(function (root) {
  'use strict';

  function read(manifest, handler, opened) {
    const profile = manifest.export_profile;
    const fields = handler.profile_fields.filter(row => row.profile === profile).map(row => row.field);
    const expected = fields.includes('retention') ? profile : 'default';
    const chosen = opened === undefined ? null : handler.links.find(link => link.component === opened).key;
    return {manifest: manifest.component, handler: handler.component, profile, fields, expected, chosen};
  }

  function describe(key, profile) {
    if (key === 'default') return 'Handler default';
    if (key === profile) return 'Profile rule';
    return key + ' rule';
  }

  const api = {read, describe};
  root.ProfileLookup = api;
  if (typeof module !== 'undefined') module.exports = api;
})(typeof window === 'undefined' ? globalThis : window);
