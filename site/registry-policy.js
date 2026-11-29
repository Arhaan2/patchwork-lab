/* Browser entry point for the registry investigation. */
(function (root) {
  'use strict';
  const data = root.PATCHWORK_REGISTRY;
  if (!data) return;
  const createStudy = root.createPairedStudy || require('./paired-policy.js');
  root.RegistryStudy = createStudy(data, 'patchwork-registry-replay-v1');
})(typeof window === 'undefined' ? globalThis : window);
