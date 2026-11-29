/* Browser entry point for the export-profile investigation. */
(function (root) {
  'use strict';
  const data = root.PATCHWORK_PROFILE;
  if (!data) return;
  const createStudy = root.createPairedStudy || require('./paired-policy.js');
  root.ProfileStudy = createStudy(data, 'patchwork-profile-replay-v1');
})(typeof window === 'undefined' ? globalThis : window);
