/* Browser entry point for the inheriting consumer investigation. */
(function (root) {
  'use strict';
  if (!root.PATCHWORK_CONSUMER) return;
  const createStudy = root.createPairedStudy || require('./paired-policy.js');
  root.ConsumerStudy = createStudy(root.PATCHWORK_CONSUMER, 'patchwork-consumer-replay-v1');
})(typeof window === 'undefined' ? globalThis : window);
