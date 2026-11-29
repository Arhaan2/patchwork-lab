/* Browser entry point for the revision investigation. */
(function (root) {
  'use strict';
  const data = root.PATCHWORK_REVISION;
  if (!data) return;
  const createStudy = root.createPairedStudy || require('./paired-policy.js');
  root.RevisionStudy = createStudy(data, 'patchwork-revision-replay-v1');
})(typeof window === 'undefined' ? globalThis : window);
